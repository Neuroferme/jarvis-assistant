# -*- coding: utf-8 -*-
"""Alerte de fin de telechargement pour Jarvis.

- surveille le dossier Telechargements de Windows (trouve par Windows, pas ecrit en dur) dans un thread separe ;
- quand un telechargement se termine (fichier temporaire .crdownload / .part / .tmp disparu, fichier final present,
  plus verrouille, au moins 50 Mo), Jarvis le dit une seule fois ;
- si un jeu surveille tourne, il attend la fin du jeu pour le dire ;
- commandes : "ouvre le dernier telechargement", "eteins le PC quand le telechargement est fini", "annule l'extinction".
Ne touche ni a l'avatar ni a LM Studio.
"""
import os
import re
import json
import time
import ctypes
import threading
import traceback
import subprocess
import unicodedata

EXT_TEMP = (".crdownload", ".part", ".tmp")
EXT_TEMP_SURS = (".crdownload", ".part")          # ceux qui comptent pour l'extinction
TAILLE_MIN_MO = 50
DEBUT_MIN_MO = 10                                 # un telechargement est annonce "commence" quand son fichier temporaire depasse ca
PAUSE_SCAN = 3.0                                  # s entre deux regards sur le dossier
ATTENTE_APRES_DISPARITION = 2.0                   # s avant de verifier le fichier final
ATTENTE_ARRET_AVANT_EXTINCTION = 15.0             # s sans telechargement actif avant d'eteindre
DELAI_ANNULATION = 20.0                           # s pour dire "annule" apres l'annonce
JEUX_PAR_DEFAUT = ["FortniteClient-Win64-Shipping.exe", "Neuroferme.exe", "cod.exe", "BlackOps6.exe"]

_log = lambda *a: None
_parler = lambda t: None
_silence = {"actif": False}

_verrou = threading.Lock()
_etat = {
    "dossier": None,
    "suivis": {},            # chemin temporaire -> {"cible": nom ou None, "vu": heure, "avant": set de fichiers finaux, "silencieux": bool}
    "annonces": [],          # phrases en attente (jeu en cours)
    "deja_annonces": set(),  # chemins deja annonces
    "dernier": None,         # chemin du dernier fichier fini
    "extinction": False,     # drapeau arme
    "sans_actif_depuis": None,
    "en_decompte": False,
    "annule_decompte": False,
    "reglages": {},
}


# ----------------------------------------------------------------------------
# outils
# ----------------------------------------------------------------------------
def _sans_accents(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn").replace("’", "'")


def dossier_telechargements():
    """Dossier Telechargements trouve par Windows (meme s'il a ete deplace) ; sinon ~/Downloads."""
    try:
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
        g = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
        p = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
            chemin = p.value
            ctypes.windll.ole32.CoTaskMemFree(p)
            if chemin and os.path.isdir(chemin):
                return chemin
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Downloads")


def _lire_reglages(dossier_reglages):
    r = {"taille_min_mo": TAILLE_MIN_MO, "debut_min_mo": DEBUT_MIN_MO, "jeux": list(JEUX_PAR_DEFAUT)}
    try:
        with open(os.path.join(dossier_reglages, "reglages_assistant.json"), encoding="utf-8") as f:
            d = json.load(f)
        v = d.get("telechargement_min_mo")
        if isinstance(v, (int, float)) and v >= 0:
            r["taille_min_mo"] = float(v)
        v = d.get("telechargement_debut_mo")
        if isinstance(v, (int, float)) and v >= 0:
            r["debut_min_mo"] = float(v)
        j = d.get("jeux_surveilles")
        if isinstance(j, list):
            r["jeux"] = [str(x).strip() for x in j if str(x).strip()]
    except Exception:
        pass
    return r


def _lister(dossier):
    """(temporaires, finaux) : dict chemin -> (taille, mtime). Ne lit que les noms et les dates."""
    temp, final = {}, {}
    try:
        with os.scandir(dossier) as it:
            for e in it:
                try:
                    if not e.is_file():
                        continue
                    st = e.stat()
                    if e.name.lower().endswith(EXT_TEMP):
                        temp[e.path] = (st.st_size, st.st_mtime)
                    else:
                        final[e.path] = (st.st_size, st.st_mtime)
                except OSError:
                    continue
    except OSError:
        pass
    return temp, final


def _nom_cible(chemin_temp):
    """Nom du fichier final deduit du temporaire ; None si Chrome l'appelle 'Unconfirmed 123456'."""
    nom = os.path.basename(chemin_temp)
    base = nom[: nom.rfind(".")] if "." in nom else nom
    if base.lower().startswith("unconfirmed") or not base.strip():
        return None
    return base


def _nom_propre(chemin):
    """Nom lisible a dire : sans extension, sans underscores, sans suites de chiffres/crochets inutiles."""
    nom = os.path.splitext(os.path.basename(chemin))[0]
    nom = re.sub(r"[_\.]+", " ", nom)
    nom = re.sub(r"[\[\(][^\]\)]*[\]\)]", " ", nom)          # (1), [1080p]...
    nom = re.sub(r"\s*-\s*", " ", nom)
    nom = re.sub(r"\s+", " ", nom).strip()
    mots = nom.split()
    if len(mots) > 6:
        mots = mots[:6]
    nom = " ".join(mots)
    if len(nom) > 60:
        nom = nom[:60].rsplit(" ", 1)[0]
    return nom or "un fichier"


def _verrouille(chemin):
    """Vrai si un autre programme ecrit encore dans le fichier (ouverture en ajout, sans rien modifier)."""
    try:
        with open(chemin, "ab"):
            return False
    except OSError:
        return True


def _jeu_en_cours():
    """Vrai si un des jeux surveilles tourne (un seul appel tasklist)."""
    jeux = [j.lower() for j in _etat["reglages"].get("jeux", [])]
    if not jeux:
        return False
    try:
        r = subprocess.run(["tasklist", "/NH", "/FO", "CSV"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=0x08000000, timeout=15)
        sortie = (r.stdout or "").lower()
        return any('"' + j + '"' in sortie for j in jeux)
    except Exception:
        return False


# ----------------------------------------------------------------------------
# detection
# ----------------------------------------------------------------------------
def _fin_de_temporaire(chemin_temp, info):
    """Un temporaire a disparu : fichier fini, ou telechargement annule ? Renvoie ('fini', chemin) / ('annule', None) / ('rien', None)."""
    time.sleep(ATTENTE_APRES_DISPARITION)
    dossier = _etat["dossier"]
    for essai in range(2):                                   # le renommage peut prendre un instant
        _, finaux = _lister(dossier)
        pris = _etat["deja_annonces"]
        cands = [c for c in finaux if c not in info["avant"] and c not in pris]
        cible = info["cible"]
        choix = None
        if cible:
            exact = [c for c in finaux if os.path.basename(c).lower() == cible.lower() and finaux[c][1] >= info["vu"] - 60]
            if exact:
                choix = exact[0]
        if choix is None and cands:
            choix = max(cands, key=lambda c: finaux[c][1])
        if choix:
            for _ in range(6):                               # antivirus / navigateur qui finit : on attend le deverrouillage
                if not _verrouille(choix):
                    break
                time.sleep(2.0)
            else:
                _log("Telechargement : fichier encore verrouille, pas d'alerte :", choix)
                return "rien", None
            return "fini", choix
        if essai == 0:
            time.sleep(3.0)
    if info["temporaire_sur"]:
        return "annule", None
    return "rien", None


def _traiter_disparition(chemin_temp, info):
    try:
        etat, chemin = _fin_de_temporaire(chemin_temp, info)
    except Exception:
        _log("Erreur alerte telechargement (fin) :", traceback.format_exc())
        return
    if etat == "annule":
        _log("Telechargement annule :", os.path.basename(chemin_temp))
        with _verrou:
            arme = _etat["extinction"]
            if arme:
                _etat["extinction"] = False
        if arme:
            _parler("Un téléchargement a été annulé, Virus. J'annule l'extinction du PC.")
        return
    if etat != "fini" or not chemin:
        return
    try:
        taille = os.path.getsize(chemin)
    except OSError:
        return
    with _verrou:
        _etat["dernier"] = chemin
        deja = chemin in _etat["deja_annonces"]
        _etat["deja_annonces"].add(chemin)
    if deja or info["silencieux"]:
        return
    if taille < _etat["reglages"].get("taille_min_mo", TAILLE_MIN_MO) * 1024 * 1024 and not info.get("debut"):
        _log("Telechargement fini mais trop petit, pas d'alerte :", os.path.basename(chemin), taille)
        return
    phrase = "Virus, le téléchargement de %s est terminé." % _nom_propre(chemin)
    _log("Telechargement fini :", chemin)
    with _verrou:
        _etat["annonces"].append(phrase)


def _annoncer_si_possible():
    """Dit les annonces en attente quand aucun jeu surveille ne tourne et que Jarvis n'est pas en silence."""
    with _verrou:
        if not _etat["annonces"]:
            return
    if _muet() or _jeu_en_cours():
        return
    with _verrou:
        phrases, _etat["annonces"] = _etat["annonces"], []
    for p in phrases:
        _parler(p)


def _actifs():
    with _verrou:
        return len([c for c, i in _etat["suivis"].items() if i["temporaire_sur"]])


def _muet():
    """Silence du film = muet. Sommeil demande par Virus = les alertes de telechargement sont dites quand meme."""
    return bool(_silence.get("actif")) and not _silence.get("sommeil")


def _annoncer_debuts(temp):
    """Dit 'le telechargement de X a commence' une seule fois, quand le fichier temporaire depasse le seuil."""
    seuil = _etat["reglages"].get("debut_min_mo", DEBUT_MIN_MO) * 1024 * 1024
    a_dire = []
    with _verrou:
        for c, (taille, _mt) in temp.items():
            info = _etat["suivis"].get(c)
            if info is None or info["silencieux"] or info.get("debut") is not None:
                continue
            if not c.lower().endswith(EXT_TEMP_SURS) or taille < seuil:
                continue
            info["debut"] = False                     # False = vu mais pas annonce (jeu / silence) ; True = annonce
            a_dire.append((c, info))
    for c, info in a_dire:
        if _muet() or _jeu_en_cours():
            _log("Telechargement commence (non annonce : jeu ou silence) :", os.path.basename(c))
            continue
        nom = info["cible"]
        phrase = ("Virus, le téléchargement de %s a commencé." % _nom_propre(nom)) if nom else "Virus, un téléchargement a commencé."
        _log("Telechargement commence :", os.path.basename(c))
        with _verrou:
            info["debut"] = True
            _etat["annonces"].append(phrase)


def _boucle():
    dossier = _etat["dossier"]
    temp0, final0 = _lister(dossier)
    maintenant = time.time()
    with _verrou:
        for c, (taille, mt) in temp0.items():
            # deja la au demarrage : jamais d'alerte ; il compte pour l'extinction seulement s'il bouge encore (< 10 min)
            if c.lower().endswith(EXT_TEMP_SURS) and maintenant - mt < 600:
                _etat["suivis"][c] = {"cible": _nom_cible(c), "vu": mt, "avant": set(final0), "silencieux": True,
                                      "temporaire_sur": True}
    _log("Alerte telechargement : surveille", dossier, "(%d fichiers deja la, ignores)" % len(final0))
    precedents = set(temp0)
    while True:
        try:
            time.sleep(PAUSE_SCAN)
            temp, final = _lister(dossier)
            maintenant = time.time()
            for c in temp:
                with _verrou:
                    nouveau = c not in _etat["suivis"] and c not in precedents
                    if nouveau:
                        _etat["suivis"][c] = {"cible": _nom_cible(c), "vu": maintenant, "avant": set(final), "silencieux": False,
                                              "temporaire_sur": c.lower().endswith(EXT_TEMP_SURS)}
            precedents |= set(temp)
            _annoncer_debuts(temp)
            disparus = []
            with _verrou:
                for c in list(_etat["suivis"]):
                    if c not in temp:
                        disparus.append((c, _etat["suivis"].pop(c)))
            for c, info in disparus:
                threading.Thread(target=_traiter_disparition, args=(c, info), name="alerte-telechargement-fin", daemon=True).start()
            _annoncer_si_possible()
            _verifier_extinction()
        except Exception:
            _log("Erreur alerte telechargement :", traceback.format_exc())
            time.sleep(30)


# ----------------------------------------------------------------------------
# extinction du PC quand le telechargement est fini
# ----------------------------------------------------------------------------
def _verifier_extinction():
    with _verrou:
        if not _etat["extinction"] or _etat["en_decompte"]:
            _etat["sans_actif_depuis"] = None
            return
        en_cours = any(i["temporaire_sur"] for i in _etat["suivis"].values())
        # un temporaire qui vient de disparaitre est encore en cours de verification : on attend aussi
        verif = any(t.name == "alerte-telechargement-fin" for t in threading.enumerate())
        if en_cours or verif:
            _etat["sans_actif_depuis"] = None
            return
        if _etat["sans_actif_depuis"] is None:
            _etat["sans_actif_depuis"] = time.time()
            return
        if time.time() - _etat["sans_actif_depuis"] < ATTENTE_ARRET_AVANT_EXTINCTION:
            return
        _etat["en_decompte"] = True
        _etat["annule_decompte"] = False
    threading.Thread(target=_decompte_extinction, name="alerte-extinction", daemon=True).start()


def _decompte_extinction():
    try:
        _silence["actif"] = False                           # l'avertissement doit etre entendu meme en mode silence
        _parler("Virus, les téléchargements sont terminés. J'éteins le PC dans %d secondes. Dis : annule l'extinction, pour m'arrêter." % int(DELAI_ANNULATION))
        _log("Extinction : decompte lance")
        fin = time.time() + DELAI_ANNULATION
        while time.time() < fin:
            time.sleep(0.5)
            with _verrou:
                if _etat["annule_decompte"] or not _etat["extinction"]:
                    _log("Extinction : annulee pendant le decompte")
                    return
                if any(i["temporaire_sur"] for i in _etat["suivis"].values()):
                    _log("Extinction : un nouveau telechargement a commence, on attend")
                    _etat["sans_actif_depuis"] = None
                    return
        with _verrou:
            if _etat["annule_decompte"] or not _etat["extinction"]:
                return
            _etat["extinction"] = False
        _log("Extinction : Windows s'eteint")
        subprocess.run(["shutdown", "/s", "/t", "8", "/c", "Jarvis : telechargements termines"], creationflags=0x08000000)
    except Exception:
        _log("Erreur extinction :", traceback.format_exc())
    finally:
        with _verrou:
            _etat["en_decompte"] = False


# ----------------------------------------------------------------------------
# commandes vocales : renvoie True si la phrase a ete prise en charge
# ----------------------------------------------------------------------------
def _dernier_fichier():
    with _verrou:
        d = _etat["dernier"]
    if d and os.path.exists(d):
        return d
    _, finaux = _lister(_etat["dossier"] or dossier_telechargements())
    if not finaux:
        return None
    return max(finaux, key=lambda c: finaux[c][1])


def commande_vocale(dem):
    d = _sans_accents(dem)
    # annuler l'extinction
    if re.search(r"\bannul\w*\b", d) and re.search(r"\b(extinction|eteindre|eteins|arret du pc|arret)\b", d):
        with _verrou:
            _etat["extinction"] = False
            _etat["annule_decompte"] = True
        try:
            subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=0x08000000, timeout=10)
        except Exception:
            pass
        _parler("D'accord Virus, j'annule l'extinction.")
        return True
    # eteindre le PC quand le telechargement est fini
    if re.search(r"\btelechargements?\b", d) and re.search(r"\b(eteins|eteindre|eteint|coupe|couper)\b", d) \
            and re.search(r"\b(pc|ordinateur|ordi|machine|windows)\b", d):
        n = _actifs()
        if n == 0:
            _parler("Aucun téléchargement n'est en cours, Virus. Je n'éteins rien.")
            return True
        with _verrou:
            _etat["extinction"] = True
            _etat["annule_decompte"] = False
            _etat["sans_actif_depuis"] = None
        _parler("D'accord Virus, j'éteindrai le PC quand %s." % ("le téléchargement sera fini" if n == 1 else "les %d téléchargements seront finis" % n))
        _log("Extinction : armee (%d telechargement(s) en cours)" % n)
        return True
    # ouvrir le dernier telechargement (sans l'executer)
    if re.search(r"\b(ouvre|ouvrir|ouvres|montre|affiche)\b", d) and re.search(r"\bdernier\b", d) \
            and re.search(r"\b(telechargement|telecharge|fichier)\w*", d):
        f = _dernier_fichier()
        if not f:
            _parler("Je ne trouve aucun fichier téléchargé, Virus.")
            return True
        try:
            subprocess.Popen(["explorer", "/select," + os.path.normpath(f)])          # on le montre, on ne l'execute pas
            _parler("Voilà, Virus. Je te montre %s dans le dossier." % _nom_propre(f))
        except Exception:
            _log("Erreur ouverture dernier telechargement :", traceback.format_exc())
            _parler("Je n'ai pas réussi à ouvrir le dossier, Virus.")
        return True
    return False


# ----------------------------------------------------------------------------
# demarrage
# ----------------------------------------------------------------------------
def demarrer(parler, log, silence, dossier_reglages, dossier=None):
    """Lance la surveillance dans un thread daemon separe."""
    global _log, _parler, _silence
    _log, _parler, _silence = log, parler, silence
    _etat["reglages"] = _lire_reglages(dossier_reglages)
    _etat["dossier"] = dossier or dossier_telechargements()
    threading.Thread(target=_boucle, name="surveille-telechargements", daemon=True).start()
