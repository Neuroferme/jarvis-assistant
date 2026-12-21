# -*- coding: utf-8 -*-
"""Telechargeur de Jarvis : trouve un logiciel sur Internet, demande l'accord de Virus, le telecharge,
le verifie (Windows Defender), le range et le decompresse.

Dossier : Bureau\\Téléchargement Jarvis\\<Nom du logiciel>\\
Regles de securite :
- Jarvis demande toujours "je le telecharge ?" avant de telecharger ;
- il ne lance JAMAIS un installateur, sauf si Virus a dit "installe" (alors seulement apres l'analyse Defender) ;
- le fichier est supprime si Defender y trouve une menace ou si son contenu ne correspond pas a son extension ;
- le zip d'origine est conserve ; la decompression est protegee contre les chemins dangereux.
"""
import os
import re
import glob
import time
import json
import shutil
import hashlib
import zipfile
import subprocess
import unicodedata
import webbrowser
from datetime import datetime
from urllib.parse import urljoin, urlparse, unquote

NOM_DOSSIER = "Téléchargement Jarvis"
EXT_OK = (".exe", ".msi", ".zip", ".7z", ".msix", ".appx")
TAILLE_MAX = 3 * 1024 ** 3            # 3 Go
TAILLE_MIN = 100 * 1024               # 100 Ko
# sites "agregateurs" qui enrobent les logiciels d'installateurs publicitaires : on ne les prend jamais
SITES_REFUSES = ("softonic", "cnet", "filehippo", "uptodown", "01net", "clubic", "malavida", "sourceforge",
                 "softpedia", "download.com", "tucows", "brothersoft", "fileplanet", "majorgeeks", "snapfiles",
                 "freeware", "telecharger.com", "commentcamarche", "journaldunet", "youtube", "facebook",
                 "wikipedia", "reddit", "amazon", "microsoft.com/fr-fr/store")
UA_WIKI = {"User-Agent": "JarvisAssistant/1.0 (assistant vocal personnel, Hautmont, France) python-requests", "Accept": "application/json"}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"}



OFFICIELS = {"7-zip": "7-zip.org", "vlc media player": "videolan.org", "winrar": "win-rar.com", "firefox": "mozilla.org",
             "notepad++": "notepad-plus-plus.org"}


def _sans_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def nom_propre(nom):
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", nom).strip(" .")
    n = re.sub(r"\s+", " ", n)
    return (n[:60] or "Logiciel").title() if n.islower() else (n[:60] or "Logiciel")


_CORRECTIONS = [
    (r"(?:7|sept|cette|set|sete|sète|seth)[\s\-]*(?:zip|zips|zippe|zippes|zipe|zeep|zib)", "7-Zip"),
    (r"(?:vé|vé\s*elle|vlc|v\.?l\.?c\.?)\s*(?:c|cé)?(?:\s*media\s*player)?", "VLC media player"),
    (r"(?:fire\s*fox|firefoxe?)", "Firefox"),
    (r"(?:note\s*pad\s*(?:\+\+|plus\s*plus|plusse?))", "Notepad++"),
    (r"(?:win\s*rar|winrare?)", "WinRAR"),
]


def corriger_nom(nom):
    """Corrige les noms que la reconnaissance vocale entend de travers (ex. '7 zips' -> '7-Zip')."""
    n = _sans_accents(nom.strip()).strip(" .,!?")
    for motif, bon in _CORRECTIONS:
        if re.fullmatch(_sans_accents(motif), n):
            return bon
    return nom.strip(" .,!?")



def _domaine_base(url):
    h = (urlparse(url).hostname or "").lower()
    p = h.split(".")
    return ".".join(p[-2:]) if len(p) >= 2 else h


def _mots(nom):
    return [m for m in re.findall(r"[a-z0-9]+", _sans_accents(nom)) if len(m) > 1]


def _score_site(url, nom):
    u = _sans_accents(url)
    if any(s in u for s in SITES_REFUSES):
        return -100
    if not url.lower().startswith("https://"):
        return -50
    h = _sans_accents(urlparse(url).hostname or "")
    sc = 0
    off = OFFICIELS.get(nom.lower().strip())
    if off and _domaine_base(url) == off:
        sc += 20
    for m in _mots(nom):
        if m in h:
            sc += 4
        elif m in u:
            sc += 1
    if "github.com" in h:
        sc += 2
    if re.search(r"/(download|downloads|telecharg|get|releases)", u):
        sc += 1
    return sc


def chercher_sites(nom, log=lambda *a: None, maxi=3):
    """Cherche sur le web les pages candidates (les plus 'officielles' d'abord)."""
    try:
        from ddgs import DDGS
    except Exception:
        try:
            from duckduckgo_search import DDGS
        except Exception as e:
            log("Telechargeur : DDGS indisponible :", e)
            return []
    urls = []
    # certains moteurs renvoient des liens de redirection ("/go/v1/...") inutilisables : on garde seulement les vrais liens https
    for moteur in ("duckduckgo", "brave", "google", "yahoo", "bing", "auto"):
        try:
            with DDGS() as d:
                for requete in (nom + " téléchargement officiel Windows", nom + " official download windows"):
                    try:
                        res = d.text(requete, max_results=8, backend=moteur) or []
                    except TypeError:
                        res = d.text(requete, max_results=8) or []
                    for r in res:
                        u = r.get("href") or r.get("url") or ""
                        if u.lower().startswith("http") and u not in urls:
                            urls.append(u)
        except Exception as e:
            log("Telechargeur : moteur %s en erreur :" % moteur, str(e)[:120])
            continue
        log("Telechargeur : moteur %s -> %d liens valides" % (moteur, len(urls)))
        if any(_score_site(u, nom) > 0 for u in urls):
            break
    notes = sorted(((_score_site(u, nom), u) for u in urls), reverse=True)
    log("Telechargeur : %d resultats, meilleurs :" % len(urls), [(s, u[:70]) for s, u in notes[:6]])
    return [u for s, u in notes if s > 0][:maxi]


_ALARME = re.compile(r"arnaque|scam|malware|phishing|hame[cç]onnage|dangereux|faux site|fake|adware|logiciel espion|spyware|unsafe|ransomware|trojan|cheval de troie", re.I)


def evaluer_site(page, nom, log=lambda *a: None):
    """Cherche sur le web si le site est fiable. Retourne ('sur'|'douteux', raison)."""
    h = (urlparse(page).hostname or "").lower()
    base = _domaine_base(page)
    if not page.lower().startswith("https://"):
        return "douteux", "le site n'est pas sécurisé"
    if _score_site(page, nom) < 1:
        return "douteux", "le nom du site ne correspond pas au logiciel"
    try:
        try:
            from ddgs import DDGS
        except Exception:
            from duckduckgo_search import DDGS
        with DDGS() as d:
            for r in d.text(base + " avis site fiable ou arnaque malware", max_results=8) or []:
                texte = (str(r.get("title", "")) + " " + str(r.get("body", ""))).lower()
                texte = re.sub(r"scam\s*(?:or|ou|/)\s*legit|legit\s*(?:or|ou)\s*scam|arnaque\s*ou\s*fiable|fiable\s*ou\s*arnaque|scam\s*(?:check|detector|adviser)", " ", texte)
                if base.lower() in texte and _ALARME.search(texte):
                    log("Telechargeur : alerte reputation sur", base, ":", texte[:160])
                    return "douteux", "des avis sur Internet parlent d'arnaque ou de virus à propos de ce site"
    except Exception as e:
        log("Telechargeur : verification de reputation impossible :", e)
        return "douteux", "je n'ai pas pu vérifier la réputation du site"
    return "sur", "le site correspond au logiciel et aucun avis d'alerte trouvé"



def _prefere_windows(url):
    u = _sans_accents(unquote(url))
    sc = 0
    if re.search(r"win|windows|x64|64", u):
        sc += 3
    if re.search(r"arm|linux|mac|osx|darwin|android|ios|source|src|portable|debug|symbols", u):
        sc -= 5
    if u.endswith(".exe") or u.endswith(".msi"):
        sc += 1
    return sc


def lien_direct(page, nom, get, log=lambda *a: None):
    """Retourne (url_du_fichier, nom_du_fichier) trouve sur une page officielle, ou None. 'get' = requests.get."""
    h = (urlparse(page).hostname or "").lower()
    m = re.match(r"https://github\.com/([^/]+)/([^/#?]+)", page)
    if m:
        try:
            r = get("https://api.github.com/repos/%s/%s/releases/latest" % (m.group(1), m.group(2)), headers=UA, timeout=15)
            if r.status_code == 200:
                actifs = [(a.get("browser_download_url", ""), a.get("name", "")) for a in r.json().get("assets", [])
                          if a.get("name", "").lower().endswith(EXT_OK)]
                actifs = [x for x in actifs if _prefere_windows(x[0]) > -5]
                actifs.sort(key=lambda x: _prefere_windows(x[0]), reverse=True)
                if actifs:
                    return actifs[0]
        except Exception as e:
            log("Telechargeur : GitHub en erreur :", e)
    try:
        r = get(page, headers=UA, timeout=15)
        if r.status_code != 200:
            return None
        html = r.text
    except Exception as e:
        log("Telechargeur : page illisible :", e)
        return None
    base = _domaine_base(page)
    trouves = []
    for href in re.findall(r'href\s*=\s*["\']([^"\'#]+)["\']', html, flags=re.I):
        u = urljoin(page, href.strip())
        chemin = urlparse(u).path.lower()
        if not chemin.endswith(EXT_OK):
            continue
        if not u.lower().startswith("https://"):
            continue
        # le fichier doit venir du meme site (ou de GitHub, utilise par beaucoup d'editeurs)
        if _domaine_base(u) != base and "github.com" not in (urlparse(u).hostname or ""):
            continue
        if any(s in _sans_accents(u) for s in SITES_REFUSES):
            continue
        trouves.append(u)
    trouves = [u for u in dict.fromkeys(trouves) if _prefere_windows(u) > -5]
    trouves.sort(key=_prefere_windows, reverse=True)
    if trouves:
        u = trouves[0]
        return u, os.path.basename(unquote(urlparse(u).path)) or "fichier"
    return None


def _contenu_ok(chemin):
    """Verifie que le contenu correspond a l'extension (evite une page web renommee en .exe)."""
    ext = os.path.splitext(chemin)[1].lower()
    with open(chemin, "rb") as f:
        t = f.read(8)
    if ext == ".exe":
        return t[:2] == b"MZ"
    if ext == ".msi":
        return t[:4] == b"\xd0\xcf\x11\xe0"
    if ext in (".zip", ".msix", ".appx"):
        return t[:2] == b"PK"
    if ext == ".7z":
        return t[:2] == b"7z"
    return False


def _sha256(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloc)
    return h.hexdigest()


def _chemin_defender():
    cands = [r"C:\Program Files\Windows Defender\MpCmdRun.exe"]
    cands += sorted(glob.glob(r"C:\ProgramData\Microsoft\Windows Defender\Platform\*\MpCmdRun.exe"), reverse=True)
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def analyser_defender(chemin, log=lambda *a: None):
    """'propre', 'menace' (confirmee par le texte de Defender) ou 'inconnu' (analyse impossible : on ne supprime rien)."""
    exe = _chemin_defender()
    if not exe:
        return "inconnu"
    try:
        r = subprocess.run([exe, "-Scan", "-ScanType", "3", "-File", chemin, "-DisableRemediation"],
                           capture_output=True, text=True, errors="replace", timeout=300, creationflags=0x08000000)
        sortie = ((r.stdout or "") + " " + (r.stderr or "")).strip()
        log("Telechargeur : Defender code", r.returncode, "|", " ".join(sortie.split())[:400])
        bas = sortie.lower()
        if re.search(r"found\s+[1-9]\d*\s+threats?", bas) or re.search(r"[1-9]\d*\s+menaces?\s+trouv", bas):
            return "menace"
        if r.returncode == 0 and ("no threats" in bas or "aucune menace" in bas or "found 0" in bas):
            return "propre"
        if r.returncode == 0:
            return "propre"
    except Exception as e:
        log("Telechargeur : Defender en erreur :", e)
    return "inconnu"


def decompresser_zip(zip_path, dest):
    """Decompresse dans 'dest' sans jamais sortir du dossier. Retourne le nombre de fichiers."""
    n = 0
    racine = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            cible = os.path.realpath(os.path.join(dest, info.filename))
            if not (cible == racine or cible.startswith(racine + os.sep)):
                continue                      # chemin dangereux ignore
            if info.is_dir():
                os.makedirs(cible, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(cible), exist_ok=True)
            with z.open(info) as src, open(cible, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
    return n


def _telecharger_fichier(url, dest_dir, nom_fichier, get, log):
    os.makedirs(dest_dir, exist_ok=True)
    nom_fichier = re.sub(r'[<>:"/\\|?*]', "_", nom_fichier) or "fichier"
    final = os.path.join(dest_dir, nom_fichier)
    part = final + ".part"
    with get(url, headers=UA, stream=True, timeout=30, allow_redirects=True) as r:
        if r.status_code != 200:
            raise RuntimeError("code %s" % r.status_code)
        if "text/html" in r.headers.get("Content-Type", "").lower():
            raise RuntimeError("c'est une page web, pas un fichier")
        taille = int(r.headers.get("Content-Length", "0") or 0)
        if taille and taille > TAILLE_MAX:
            raise RuntimeError("fichier trop gros")
        total = 0
        with open(part, "wb") as f:
            for bloc in r.iter_content(1024 * 256):
                if not bloc:
                    continue
                total += len(bloc)
                if total > TAILLE_MAX:
                    raise RuntimeError("fichier trop gros")
                f.write(bloc)
    if total < TAILLE_MIN:
        os.remove(part)
        raise RuntimeError("fichier trop petit")
    if os.path.exists(final):
        os.remove(final)
    os.replace(part, final)
    return final


def telecharger(nom, installer, parler, demander_oui_non, log, dossier_bureau, get=None):
    """Pipeline complet. A lancer dans un thread. 'installer' = Virus a dit 'installe'."""
    if get is None:
        import requests
        get = requests.get
    try:
        brut = nom
        nom = corriger_nom(nom)
        log("Telechargeur : nom entendu '%s' -> '%s'" % (brut, nom))
        parler("Je cherche %s sur Internet, Virus." % nom)
        sites = chercher_sites(nom, log)
        if not sites:
            parler("Je n'ai pas trouvé de site officiel pour %s, Virus." % nom)
            return
        trouve = None
        page_ok = None
        for page in sites:
            trouve = lien_direct(page, nom, get, log)
            log("Telechargeur : page", page[:80], "->", (trouve[1] if trouve else "aucun lien direct"))
            if trouve:
                page_ok = page
                break
        if not trouve:
            webbrowser.open(sites[0])
            parler("Je n'ai pas trouvé de lien direct, Virus. Je t'ai ouvert la page %s." % (urlparse(sites[0]).hostname or "officielle"))
            return
        url, fichier = trouve
        site = urlparse(url).hostname or ""
        niveau, raison = evaluer_site(page_ok, nom, log)
        if niveau == "sur":
            question = "J'ai trouvé %s sur %s, un site qui a l'air officiel et sûr : %s. Je le télécharge ?" % (nom, site, fichier)
        else:
            question = ("Attention Virus, je ne peux pas confirmer que %s est sûr : %s. Tu veux quand même que je télécharge %s ?"
                        % (site, raison, nom))
        if not demander_oui_non(question):
            parler("D'accord, j'annule, Virus.")
            return
        dossier = os.path.join(dossier_bureau(), NOM_DOSSIER, nom_propre(nom))
        parler("Je télécharge, Virus.")
        chemin = _telecharger_fichier(url, dossier, fichier, get, log)
        if not _contenu_ok(chemin):
            os.remove(chemin)
            parler("Le fichier téléchargé n'est pas ce qu'il prétend être, je l'ai supprimé, Virus.")
            return
        verdict = analyser_defender(chemin, log)
        if verdict == "menace":
            os.remove(chemin)
            parler("Attention Virus, Windows a trouvé une menace dans ce fichier. Je l'ai supprimé.")
            return
        empreinte = _sha256(chemin)
        n = 0
        if chemin.lower().endswith(".zip"):
            n = decompresser_zip(chemin, dossier)
        with open(os.path.join(dossier, "INFOS_Jarvis.txt"), "w", encoding="utf-8") as f:
            f.write("Logiciel : %s\nSite : %s\nFichier : %s\nAdresse : %s\nDate : %s\nSHA-256 : %s\nAnalyse Windows Defender : %s\nVerification du site : %s (%s)\n"
                    % (nom, page_ok, fichier, url, datetime.now().strftime("%Y-%m-%d %H:%M"), empreinte, verdict, niveau, raison))
        analyse = "analysé par Windows, rien trouvé" if verdict == "propre" else "mais Windows n'a pas pu l'analyser, ne l'ouvre pas sans vérifier"
        if n:
            parler("C'est fait, Virus. %s est décompressé dans Téléchargement Jarvis, %s." % (nom, analyse))
        else:
            parler("C'est fait, Virus. %s est dans Téléchargement Jarvis, %s." % (nom, analyse))
        if installer and chemin.lower().endswith((".exe", ".msi")) and verdict == "propre" and niveau == "sur":
            parler("Je lance l'installation, suis les étapes à l'écran.")
            os.startfile(chemin)
        elif installer and (verdict != "propre" or niveau != "sur"):
            parler("Je ne lance pas l'installation : le site n'est pas confirmé sûr ou l'analyse n'est pas propre. Fais-le toi-même si tu es sûr, Virus.")
    except Exception as e:
        log("Telechargeur : erreur :", e)
        parler("Le téléchargement a échoué, Virus.")


def _walk_videos(o, out):
    if isinstance(o, dict):
        vr = o.get("videoRenderer")
        if isinstance(vr, dict) and vr.get("videoId"):
            try:
                titre = "".join(r.get("text", "") for r in vr["title"]["runs"])
            except Exception:
                titre = ""
            duree = (vr.get("lengthText") or {}).get("simpleText", "")
            try:
                chaine = vr["ownerText"]["runs"][0]["text"]
            except Exception:
                chaine = ""
            out.append({"id": vr["videoId"], "titre": titre, "duree": duree, "chaine": chaine})
        for v in o.values():
            _walk_videos(v, out)
    elif isinstance(o, list):
        for v in o:
            _walk_videos(v, out)


def _secondes(duree):
    try:
        p = [int(x) for x in duree.split(":")]
    except Exception:
        return 0
    s = 0
    for x in p:
        s = s * 60 + x
    return s


def durees_reelles_film(titre, get, log):
    """Duree officielle du film (en minutes) d'apres Wikidata. Renvoie une liste [(minutes, description)] (plusieurs films peuvent porter le meme titre)."""
    res = []
    for langue in ("fr", "en"):
        try:
            r = get("https://www.wikidata.org/w/api.php", params={"action": "wbsearchentities", "search": titre, "language": langue,
                    "uselang": langue, "type": "item", "limit": 8, "format": "json"}, headers=UA_WIKI, timeout=12)
            if r.status_code != 200:
                log("Film : Wikidata code", r.status_code)
                continue
            items = [it for it in r.json().get("search", []) if re.search(r"\bfilm\b|movie", str(it.get("description", "")), re.I)]
            if not items:
                continue
            ids = "|".join(it["id"] for it in items[:6])
            r2 = get("https://www.wikidata.org/w/api.php", params={"action": "wbgetentities", "ids": ids, "props": "claims", "format": "json"},
                     headers=UA_WIKI, timeout=12)
            ents = r2.json().get("entities", {})
            for it in items[:6]:
                try:
                    amount = ents[it["id"]]["claims"]["P2047"][0]["mainsnak"]["datavalue"]["value"]["amount"]
                    minutes = float(str(amount).lstrip("+"))
                    if 20 <= minutes <= 600:
                        res.append((minutes, str(it.get("description", ""))))
                except Exception:
                    continue
            if res:
                break
        except Exception as e:
            log("Film : duree reelle introuvable (%s) :" % langue, str(e)[:100])
    log("Film : durees reelles trouvees :", [(int(mi), d[:50]) for mi, d in res])
    return res


_MAUVAIS_TITRES = re.compile(r"analys|bande[- ]?annonce|trailer|extrait|r[ée]sum[ée]|r[ée]action|react|explication|expliqu|making of|parodie|gameplay|critique|anecdote|top \d|\bfaits?\b|scene|sc[èe]ne|clip", re.I)


def chercher_film_youtube(titre, requete, get, log, runtimes=None):
    """Lit la page de resultats YouTube et renvoie le 1er resultat qui ressemble a un VRAI film (long, titre qui correspond)."""
    from urllib.parse import quote
    url = "https://www.youtube.com/results?search_query=" + quote(requete)
    r = get(url, headers=dict(UA, **{"Accept-Language": "fr-FR,fr;q=0.9"}), cookies={"SOCS": "CAI", "CONSENT": "YES+1"}, timeout=15)
    if r.status_code != 200:
        log("Film : YouTube code", r.status_code)
        return None
    mm = re.search(r"ytInitialData\s*=\s*(\{.+?\});</script>", r.text, re.S)
    if not mm:
        log("Film : page YouTube illisible (pas de donnees)")
        return None
    data = json.loads(mm.group(1))
    vids = []
    _walk_videos(data, vids)
    log("Film : %d videos lues sur YouTube" % len(vids))
    mots = [w for w in _mots(titre) if len(w) >= 3 and w not in ("les", "des", "film", "complet", "francais")]
    phrase = " ".join(w for w in _mots(titre) if w not in ("le", "la", "les", "un", "une", "l"))
    bons = []
    for i, v in enumerate(vids):
        t = _sans_accents(v["titre"])
        mn = _secondes(v["duree"]) / 60.0
        if runtimes:
            # la video doit avoir la meme duree que le vrai film (a quelques minutes pres)
            if not any(abs(mn - rt) <= max(8.0, rt * 0.07) for rt, _d in runtimes):
                continue
        elif mn < 70:                                # duree reelle inconnue : au moins 1 h 10
            continue
        if _MAUVAIS_TITRES.search(v["titre"]):
            continue
        if mots and not any(w in t for w in mots):
            continue
        t_mots = " ".join(re.findall(r"[a-z0-9]+", t))
        phrase_c = " ".join(re.findall(r"[a-z0-9]+", _sans_accents(" ".join(w for w in re.findall(r"[\w']+", titre) if _sans_accents(w) not in ("le", "la", "les", "un", "une", "l")))))
        pos = t_mots.find(phrase_c) if phrase_c else 0
        if phrase_c and pos >= 0:
            suite = t_mots[pos + len(phrase_c):].split()
            if suite and re.fullmatch(r"\d{1,2}|ii|iii|iv|vi|vii|viii|ix", suite[0]):
                continue                              # « Titanic 2 » n'est pas « Titanic »
        bons.append((pos if pos >= 0 else 999, i, v))   # le titre dit au tout debut du titre de la video passe en premier
    if not bons:
        return None
    bons.sort(key=lambda z: (z[0], z[1]))
    return bons[0][2]



def ouvrir_film_youtube(titre, parler, log, demander=None, plein_ecran=None):
    """Cherche un film sur YouTube et ouvre sa page (on le REGARDE, on ne le telecharge pas)."""
    from urllib.parse import quote
    titre = re.sub(r"\b(?:sur|dans)\s+youtube\b|\bgratuit(?:ement)?\b|\bs'il (?:te|vous) pla[iî]t\b", " ", titre, flags=re.I)
    titre = re.sub(r"\s+", " ", titre).strip(" .,!?:;")
    if not titre:
        parler("Quel film veux-tu, Virus ?")
        return
    parler("Je cherche %s sur YouTube, Virus." % titre)
    requete = titre + " film complet en français"
    url = None
    titre_trouve = ""
    infos = ""
    duree_txt = ""
    runtimes = []
    try:
        import requests as _rq
        runtimes = durees_reelles_film(titre, _rq.get, log)
        v = chercher_film_youtube(titre, requete, _rq.get, log, runtimes)
        if v:
            url = "https://www.youtube.com/watch?v=" + v["id"]
            titre_trouve = v["titre"][:90]
            h_, m_, s_ = (_secondes(v["duree"]) // 3600, (_secondes(v["duree"]) % 3600) // 60, 0)
            infos = " (%d h %02d, chaîne %s)" % (h_, m_, v["chaine"][:40])
        elif runtimes:
            rt = max(runtimes)[0]
            duree_txt = "%d h %02d" % (int(rt) // 60, int(rt) % 60)
    except Exception as e:
        log("Film : lecture directe de YouTube impossible :", str(e)[:150])
    try:
        if url:
            raise StopIteration
        try:
            from ddgs import DDGS
        except Exception:
            from duckduckgo_search import DDGS
        for moteur in ("google", "duckduckgo", "brave", "yahoo", "auto"):
            try:
                with DDGS() as d:
                    try:
                        res = d.text("site:youtube.com/watch " + requete, max_results=8, backend=moteur) or []
                    except TypeError:
                        res = d.text("site:youtube.com/watch " + requete, max_results=8) or []
                for r in res:
                    u = r.get("href") or r.get("url") or ""
                    if re.match(r"https://(?:www\.)?youtube\.com/watch\?v=[\w-]{11}", u):
                        url = u
                        titre_trouve = re.sub(r"\s*-\s*YouTube\s*$", "", str(r.get("title", ""))).strip()[:90]
                        break
            except Exception as e:
                log("Film : moteur %s en erreur :" % moteur, str(e)[:100])
            if url:
                break
    except StopIteration:
        pass
    except Exception as e:
        log("Film : recherche impossible :", e)
    if url:
        log("Film : trouve", url, "|", titre_trouve)
        question = "J'ai trouvé %s sur YouTube%s. Je le lance ?" % (("« " + titre_trouve + " »") if titre_trouve else "un film pour " + titre, infos)
        if demander is not None and not demander(question):
            parler("D'accord, je ne le lance pas, Virus.")
            return
        page = url
    else:
        page = "https://www.youtube.com/results?search_query=" + quote(requete)
    log("Film : ouverture", page)
    try:
        os.startfile(page)
    except Exception as e:
        log("Film : ouverture impossible :", e)
        parler("Je n'arrive pas à ouvrir YouTube, Virus.")
        return
    if not url:
        if duree_txt:
            parler("Aucune vidéo YouTube n'a la durée du vrai film, qui fait %s, Virus. Je t'ai ouvert les résultats pour %s." % (duree_txt, titre))
        else:
            parler("Je n'ai pas trouvé le film précisément, je t'ai ouvert les résultats YouTube pour %s, Virus." % titre)
        return
    if plein_ecran is not None:
        time.sleep(8)          # laisse la page et la video se charger
        try:
            plein_ecran()
        except Exception as e:
            log("Film : plein ecran impossible :", e)
            parler("Le film est lancé mais je n'ai pas pu le mettre en plein écran, Virus.")
            return
        parler("C'est lancé en plein écran, Virus. Bon film.")
    else:
        parler("Voilà la page du film, Virus.")
