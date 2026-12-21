# -*- coding: utf-8 -*-
"""Cle Gemini de la personne : rangement local, test, et discussion de secours quand LM Studio n'est pas la.
Bibliotheque standard seulement. La cle reste sur CE PC (chiffree pour le compte Windows quand c'est possible)."""
import os, sys, re, json, base64, urllib.request, urllib.error

ICI = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("JARVIS_GEMINI_BASE", "https://generativelanguage.googleapis.com")
NOM_FICHIER = "gemini_cle.json"
PREFERES = [r"gemma-4-31b", r"gemma-4", r"gemini-[\d.]+-flash-lite", r"gemini-[\d.]+-flash", r"gemma-3-27b"]
_modele_cache = {}


class QuotaAtteint(Exception):
    pass


def dossier():
    return os.environ.get("JARVIS_INSTALL") or os.path.dirname(ICI)


def _chemin(dos=None):
    return os.path.join(dos or dossier(), NOM_FICHIER)


def _dpapi(donnees, chiffrer):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    entree = BLOB(len(donnees), ctypes.cast(ctypes.create_string_buffer(donnees, len(donnees)), ctypes.POINTER(ctypes.c_char)))
    sortie = BLOB()
    f = ctypes.windll.crypt32.CryptProtectData if chiffrer else ctypes.windll.crypt32.CryptUnprotectData
    ok = f(ctypes.byref(entree), None, None, None, None, 0, ctypes.byref(sortie))
    if not ok:
        raise OSError("DPAPI")
    try:
        return ctypes.string_at(sortie.pbData, sortie.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(sortie.pbData)


def enregistrer_cle(cle, dos=None):
    cle = (cle or "").strip()
    chemin = _chemin(dos)
    essais = []
    if sys.platform == "win32":
        try:
            essais.append({"mode": "windows", "cle": base64.b64encode(_dpapi(cle.encode("utf-8"), True)).decode()})
        except Exception:
            pass
    essais.append({"mode": "clair", "cle": base64.b64encode(cle.encode("utf-8")).decode()})
    for contenu in essais:
        tmp = chemin + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(contenu, f)
        os.replace(tmp, chemin)
        if lire_cle(dos) == cle:
            return contenu["mode"]
    raise OSError("enregistrement impossible")


def lire_cle(dos=None):
    try:
        with open(_chemin(dos), encoding="utf-8") as f:
            d = json.load(f)
        brut = base64.b64decode(d["cle"])
        if d.get("mode") == "windows":
            brut = _dpapi(brut, False)
        return brut.decode("utf-8").strip() or None
    except Exception:
        return None


def retirer_cle(dos=None):
    try:
        os.remove(_chemin(dos))
    except OSError:
        pass


def _appel(methode, chemin, cle, corps=None, delai=30):
    data = json.dumps(corps).encode("utf-8") if corps is not None else None
    req = urllib.request.Request(BASE + chemin, data=data, method=methode,
                                 headers={"x-goog-api-key": cle, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=delai) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception:
        return 0, {}


def tester_cle(cle):
    """-> (ok, message simple). Ne consomme pas de reponses gratuites : on liste seulement les modeles."""
    cle = (cle or "").strip()
    if len(cle) < 20 or " " in cle:
        return False, "Ça ne ressemble pas à une clé. Elle fait environ 39 signes, sans espace."
    s, j = _appel("GET", "/v1beta/models?pageSize=200", cle)
    if s == 0:
        return False, "Pas de connexion à internet : impossible de vérifier la clé maintenant."
    if s == 429:
        return True, "La clé est bonne, mais la limite gratuite du moment est atteinte. Elle marchera plus tard."
    if s != 200:
        return False, "Cette clé n'est pas acceptée par Google. Vérifie qu'elle est complète."
    modeles = [m.get("name", "").split("/")[-1] for m in j.get("models", [])
               if "generateContent" in m.get("supportedGenerationMethods", [])]
    _modele_cache[cle] = _meilleur(modeles)
    return True, "La clé est bonne."


def _meilleur(modeles):
    for motif in PREFERES:
        for m in modeles:
            if re.search(motif, m) and "preview" not in m and "image" not in m and "tts" not in m:
                return m
    return modeles[0] if modeles else None


def modele(cle):
    if cle in _modele_cache:
        return _modele_cache[cle]
    s, j = _appel("GET", "/v1beta/models?pageSize=200", cle)
    liste = [m.get("name", "").split("/")[-1] for m in j.get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])] if s == 200 else []
    _modele_cache[cle] = _meilleur(liste)
    return _modele_cache[cle]


def discuter(question, consigne, cle=None, max_tokens=400, delai=45):
    """Retourne le texte de la reponse. Leve QuotaAtteint si la limite gratuite est atteinte, OSError sinon."""
    cle = cle or lire_cle()
    if not cle:
        raise OSError("pas de cle")
    m = modele(cle)
    if not m:
        raise OSError("aucun modele")
    corps = {"contents": [{"role": "user", "parts": [{"text": consigne + "\n\nQuestion : " + question}]}],
             "generationConfig": {"temperature": 0.7, "maxOutputTokens": int(max_tokens)}}
    s, j = _appel("POST", "/v1beta/models/%s:generateContent" % m, cle, corps, delai=delai)
    if s == 429:
        raise QuotaAtteint()
    if s != 200:
        raise OSError("Gemini %s" % s)
    try:
        texte = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"]).strip()
    except Exception:
        texte = ""
    if not texte:
        raise OSError("reponse vide")
    return re.sub(r"[*#`_]+", "", texte)
