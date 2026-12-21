# -*- coding: utf-8 -*-
"""Jarvis : commandes video.
 - "clique sur le deuxieme lien / la troisieme video" sur une page de resultats YouTube : clic, puis plein ecran
 - "recule de 10 secondes", "avance de 5 minutes" dans la video qui joue (touches J et L de YouTube)
Les fonctions de lecture de texte sont pures (testables sans Windows). Les autres recoivent leurs outils
(parler, log, capture d'ecran, OCR...) dans le dictionnaire 'o' donne par discussion_fluide.
"""
import re
import time
import unicodedata


def _sa(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")


# ---------------------------------------------------------------- comprendre la phrase
_ORD = {
    "premier": 1, "premiere": 1, "1er": 1, "1ere": 1, "deuxieme": 2, "second": 2, "seconde": 2, "troisieme": 3,
    "quatrieme": 4, "cinquieme": 5, "sixieme": 6, "septieme": 7, "huitieme": 8, "neuvieme": 9, "dixieme": 10,
    "onzieme": 11, "douzieme": 12, "treizieme": 13, "quatorzieme": 14, "quinzieme": 15,
}


def ordinal(txt):
    """'clique sur le deuxieme lien' -> 2. None si aucun numero."""
    t = _sa(txt)
    for mot, n in _ORD.items():
        if re.search(r"\b" + mot + r"\b", t):
            return n
    m = re.search(r"\b(?:numero|n°)\s*(\d{1,2})\b", t) or re.search(r"\b(\d{1,2})\s*(?:er|ere|re|e|eme|ieme|nd|nde)\b", t) \
        or re.search(r"\b(?:lien|video|resultat)\s+(\d{1,2})\b", t) or re.search(r"\ble\s+(\d{1,2})\b", t)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 30:
            return n
    return None


_NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
            "dix": 10, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20, "trente": 30, "quarante": 40,
            "cinquante": 50, "soixante": 60}


def saut(txt):
    """'recule de 10 secondes' -> (-1, 10) ; 'avance de cinq minutes' -> (1, 300). None si ce n'est pas une demande de saut."""
    t = _sa(txt)
    if re.search(r"\b(recule|reculer|recules|reculez|retourne|retourner|reviens|retour)\b|en arriere", t):
        sens = -1
    elif re.search(r"\b(avance|avancer|avances|avancez|saute|sauter)\b|plus loin|en avant", t):
        sens = 1
    else:
        return None
    m = re.search(r"\b(\d+|" + "|".join(_NOMBRES) + r")\s*(secondes?|secs?|minutes?|mins?)\b", t)
    if not m:
        return None
    n = int(m.group(1)) if m.group(1).isdigit() else _NOMBRES[m.group(1)]
    sec = n * 60 if m.group(2).startswith("min") else n
    return sens, sec


def duree_texte(sec):
    if sec < 60:
        return "%d secondes" % sec
    mn, s = divmod(sec, 60)
    base = "1 minute" if mn == 1 else "%d minutes" % mn
    return base if not s else "%s %d" % (base, s)


# ---------------------------------------------------------------- lire la page de resultats
def _egal(a, b):
    import difflib
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def badges(lignes, largeur):
    """lignes = [(texte, x, y, l, h)] lues sur l'image. Chaque vraie video a un TITRE en gros caracteres (hauteur >= 17)
    dans la colonne du milieu. Renvoie un element par video, de haut en bas : (cle, x_clic, y_clic, 0, 0).
    Les pubs (mot 'Sponsorise' sous le titre), les Shorts (autres colonnes) et les playlists a droite ne comptent pas."""
    cand = [(t, x, y, w, h) for t, x, y, w, h in lignes if h >= 17 and y > 215 and x > 300 and len(t.strip()) >= 6]
    if not cand:
        return []
    # colonne : l'abscisse la plus frequente (a 25 pixels pres) parmi les gros textes
    best = max(cand, key=lambda c: sum(1 for d in cand if abs(d[1] - c[1]) <= 25))
    col = [c for c in cand if abs(c[1] - best[1]) <= 25]
    col.sort(key=lambda c: c[2])
    # un titre sur deux lignes = une seule video
    titres = []
    for c in col:
        if titres and c[2] - titres[-1][2] <= 32:
            continue
        titres.append(c)
    res = []
    for t, x, y, w, h in titres:
        pub = any("sponsoris" in _sa(t2) and abs(x2 - x) < 60 and y + 20 <= y2 <= y + 200 for t2, x2, y2, w2, h2 in lignes)
        if pub:
            continue
        cle = re.sub(r"[^a-z0-9]", "", _sa(t))[:40]
        res.append((cle, x + min(w, 300) // 2, y + h // 2, x, y))
    return res


def fusion(avant, cur):
    """Colle la liste lue apres un defilement a celle d'avant. Renvoie (retire, k) : 'retire' elements coupes en haut
    de 'cur' (0 ou 1) puis k elements communs. None si on ne retrouve pas le raccord."""
    for retire in (0, 1):
        c2 = cur[retire:]
        for k in range(min(len(avant), len(c2)), 0, -1):
            if all(_egal(a, b) for a, b in zip(avant[-k:], c2[:k])):
                return retire, k
    return None


# ---------------------------------------------------------------- agir sur l'ecran
def cliquer_video(n, o):
    """Clique sur la n-ieme vraie video de la page de resultats YouTube qui est ouverte, puis plein ecran."""
    import pyautogui
    pyautogui.FAILSAFE = False
    parler, log = o["parler"], o["log"]
    fen = o["fenetres_youtube"]()
    if not fen:
        parler("Je ne vois pas de page YouTube, Virus.")
        return False
    h = o["premier_plan"](fen)
    with o["verrou"]:
        pyautogui.press("home")          # on compte depuis le haut de la page
        time.sleep(0.9)
    toutes, cible = [], None
    for tour in range(8):
        img, gauche, haut = o["capture"](h)
        lignes = o["ocr"](img)
        bs = badges(lignes, img.width)
        cur = [b[0] for b in bs]
        if tour == 0:
            log("Video : taille image", img.width, "x", img.height, "- lignes lues :", len(lignes))
            log("Video : texte du centre :", [(a[:45], b, c, e) for a, b, c, d, e in lignes if b > 250 and c > 130][:70])
        log("Video : tour", tour, "- videos reperees :", len(cur))
        if tour == 0:
            offset, ajoute = 0, len(cur)
            toutes = list(cur)
        elif not toutes:
            offset, ajoute = 0, len(cur)
            toutes = list(cur)
        else:
            f = fusion(toutes, cur)
            if f is None:
                log("Video : raccord introuvable entre deux defilements")
                parler("Je n'arrive pas à compter plus bas sur cette page, Virus.")
                return False
            retire, k = f
            offset = len(toutes) - k - retire
            ajoute = len(cur) - retire - k
            toutes.extend(cur[retire + k:])
        if len(toutes) >= n:
            idx = n - 1 - offset
            if 0 <= idx < len(bs):
                cible = (bs[idx], gauche, haut)
                break
        if tour > 0 and ajoute <= 0:
            break                         # en bas de la page
        with o["verrou"]:
            pyautogui.press("pagedown")
            time.sleep(1.2)
    if not cible:
        if toutes:
            parler("Je ne vois que %d vidéo%s sur cette page, Virus." % (len(toutes), "s" if len(toutes) > 1 else ""))
        else:
            parler("Je ne vois aucune vidéo, Virus. Tu es bien sur une page de résultats YouTube ?")
        return False
    (_t, bx, by, _w, _h), gauche, haut = cible
    x, y = gauche + bx, haut + by
    log("Video : clic sur la video", n, "en", x, y, "(pastille", _t, ")")
    parler("Je clique sur la %s vidéo." % ("première" if n == 1 else "%de" % n))
    with o["verrou"]:
        pyautogui.moveTo(x, y, duration=0.25)
        pyautogui.click()
    time.sleep(3.5)
    o["plein_ecran"]()
    return True


def sauter(sens, sec, o):
    """Recule ou avance dans la video YouTube qui joue : J = -10 s, L = +10 s."""
    import pyautogui
    pyautogui.FAILSAFE = False
    parler, log = o["parler"], o["log"]
    n = max(1, int(round(sec / 10.0)))
    if n > 120:
        parler("Je ne saute pas plus de 20 minutes d'un coup, Virus.")
        return False
    etats = o["etats"]()
    if etats is not None and not etats:
        parler("Aucune vidéo n'est en route, Virus.")
        return False
    fen = o["fenetres_youtube"]()
    if not fen:
        parler("Je ne trouve pas la vidéo YouTube, Virus.")
        return False
    o["premier_plan"](fen)
    with o["verrou"]:
        pyautogui.press("l" if sens > 0 else "j", presses=n, interval=0.05)
    log("Video : saut", sens * n * 10, "secondes")
    parler(("J'avance de %s." if sens > 0 else "Je recule de %s.") % duree_texte(n * 10))
    return True


def defiler(sens, o):
    """'descends' / 'remonte' : fait defiler la page YouTube d'un ecran (touches Page suivante / Page precedente)."""
    import pyautogui
    pyautogui.FAILSAFE = False
    fen = o["fenetres_youtube"]()
    if not fen:
        o["parler"]("Je ne vois pas de page YouTube, Virus.")
        return False
    o["premier_plan"](fen)
    with o["verrou"]:
        pyautogui.press("pagedown" if sens > 0 else "pageup")
    o["log"]("Video : defilement", "bas" if sens > 0 else "haut")
    return True


# ---------------------------------------------------------------- numeros affiches sur la page
_etat = {"items": {}, "proc": None, "youtube": False}


def actif():
    p = _etat["proc"]
    return bool(_etat["items"]) and p is not None and p.poll() is None


def numero(txt):
    """Numero demande : 'clique sur le 3', 'trois', 'la deuxieme'. None si rien."""
    n = ordinal(txt)
    if n:
        return n
    mots = _sa(txt).replace("-", " ").split()
    if len(mots) > 6:
        return None
    for m in mots:
        if m.isdigit() and 1 <= int(m) <= 40:
            return int(m)
        if m in _NOMBRES and m not in ("une",):
            return _NOMBRES[m]
    return None


_NAV = {"menu", "accueil", "films", "series", "serie", "film", "connexion", "se connecter", "s'inscrire", "inscription",
        "rechercher", "recherche", "voir plus", "voir tout", "plus", "mon compte", "profil", "parametres", "aide", "nouveautes",
        "tout", "home", "login", "search", "ma liste", "mes listes", "reprendre", "en savoir plus"}


def generique(lignes, largeur, hauteur):
    """Pour les sites de streaming : numerote les titres (texte de meme taille, sous la barre du navigateur).
    Renvoie [(cle, x_clic, y_clic, x, y)] dans l'ordre de lecture (rangee par rangee, de gauche a droite)."""
    cand = [(t, x, y, w, h) for t, x, y, w, h in lignes
            if y > 150 and y < hauteur - 25 and len(re.sub(r"[^A-Za-z0-9\u00C0-\u00FF]", "", t)) >= 3 and h >= 13
            and _sa(t).strip(" .:") not in _NAV]
    if not cand:
        return []
    from collections import Counter
    longs = [c for c in cand if len(c[0].strip()) >= 8] or cand
    hmode = Counter(c[4] // 2 for c in longs).most_common(1)[0][0] * 2
    cand = [c for c in cand if abs(c[4] - hmode) <= 3]
    cand.sort(key=lambda c: (c[2], c[1]))
    # un titre sur deux lignes = un seul element
    groupes = []
    for c in cand:
        for g in groupes:
            if abs(g[1] - c[1]) <= 40 and 0 < c[2] - g[2] <= hmode + 16 and len(g) == 5:
                break
        else:
            groupes.append(c)
    groupes = groupes[:40]
    groupes.sort(key=lambda c: (c[2] // 70, c[1]))
    res = []
    for t, x, y, w, h in groupes:
        res.append((re.sub(r"[^a-z0-9]", "", _sa(t))[:30], x + min(w, 250) // 2, y + h // 2, x, y))
    return res


_SCRIPT_OVERLAY = '\nimport sys, json, time\nimport tkinter as tk\nd = json.loads(sys.argv[1])\ng, h0, w, h, duree = d["g"], d["h"], d["w"], d["hh"], d["duree"]\nroot = tk.Tk()\nroot.overrideredirect(True)\nroot.attributes("-topmost", True)\nroot.configure(bg="#010101")\nroot.attributes("-transparentcolor", "#010101")\nroot.geometry("%dx%d%+d%+d" % (w, h, g, h0))\ncv = tk.Canvas(root, bg="#010101", highlightthickness=0)\ncv.pack(fill="both", expand=True)\nfor n, lx, ly in d["items"]:\n    bx, by = lx - g - 44, ly - h0 - 4\n    if bx < 2:\n        bx = lx - g + 2\n    cv.create_rectangle(bx, by, bx + 38, by + 32, fill="#ffd400", outline="black", width=2)\n    cv.create_text(bx + 19, by + 16, text=str(n), font=("Arial", 17, "bold"), fill="black")\nroot.update_idletasks()\ntry:\n    import ctypes\n    u = ctypes.windll.user32\n    hw = u.GetParent(root.winfo_id()) or root.winfo_id()\n    st = u.GetWindowLongW(hw, -20)\n    u.SetWindowLongW(hw, -20, st | 0x80000 | 0x20 | 0x08000000 | 0x80)\nexcept Exception:\n    pass\nroot.after(int(duree * 1000), root.destroy)\nroot.mainloop()\n'


def _fermer_overlay():
    p = _etat["proc"]
    if p is not None and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=2)
        except Exception:
            pass
    _etat["proc"] = None
    _etat["items"] = {}


def _overlay(items, gauche, haut, larg, haut_img, duree=75):
    """Les numeros sont affiches par un petit programme a part (pas dans Jarvis) : pas de risque de le faire planter."""
    import subprocess
    import sys
    import json
    donnees = {"g": gauche, "h": haut, "w": larg, "hh": haut_img, "duree": duree,
               "items": [[n, v[2], v[3]] for n, v in items.items()]}
    _etat["proc"] = subprocess.Popen([sys.executable, "-c", _SCRIPT_OVERLAY, json.dumps(donnees)],
                                     creationflags=0x08000000)


def afficher(o):
    """Affiche un numero sur chaque video / titre de la page ouverte (YouTube ou site de streaming)."""
    import ctypes
    parler, log = o["parler"], o["log"]
    _fermer_overlay()
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    titre = o["titre"](h) or ""
    if not any(k in titre for k in ("Chrome", "Firefox", "Edge", "Opera", "Brave")):
        fen = o["fenetres_youtube"]()
        if not fen:
            parler("Je ne vois pas de page de vidéos ouverte, Virus.")
            return False
        h = o["premier_plan"](fen)
        titre = o["titre"](h) or ""
    img, gauche, haut = o["capture"](h)
    lignes = o["ocr"](img)
    youtube = "YouTube" in titre
    items = badges(lignes, img.width) if youtube else generique(lignes, img.width, img.height)
    log("Numeros : page", "YouTube" if youtube else "autre site", "-", len(lignes), "lignes lues,", len(items), "reperes")
    if not youtube:
        log("Numeros : texte lu :", [(a[:35], b, c, e) for a, b, c, d, e in lignes if c > 150][:60])
    if not items:
        parler("Je ne trouve rien à numéroter sur cette page, Virus.")
        return False
    abs_items = {}
    for i, (_k, cx, cy, lx, ly) in enumerate(items, 1):
        abs_items[i] = (gauche + cx, haut + cy, gauche + lx, haut + ly)
    _etat["youtube"] = youtube
    _overlay(abs_items, gauche, haut, img.width, img.height)
    time.sleep(0.6)
    _etat["items"] = abs_items
    parler("J'ai numéroté %d éléments. Dis : clique sur le 3, par exemple." % len(abs_items))
    return True


def cacher(o=None):
    if _etat["proc"] is not None:
        _fermer_overlay()
        if o:
            o["parler"]("C'est enlevé, Virus.")
    return True


def cliquer_numero(n, o):
    import pyautogui
    pyautogui.FAILSAFE = False
    parler, log = o["parler"], o["log"]
    it = _etat["items"].get(n)
    if not it:
        parler("Le numéro %d n'existe pas, Virus. Il y en a %d." % (n, len(_etat["items"])))
        return False
    youtube = _etat["youtube"]
    x, y = it[0], it[1]
    _fermer_overlay()
    log("Numeros : clic sur le numero", n, "en", x, y)
    parler("Je clique sur le %d." % n)
    with o["verrou"]:
        pyautogui.moveTo(x, y, duration=0.25)
        pyautogui.click()
    if youtube:
        time.sleep(3.5)
        o["plein_ecran"]()
    return True


def revenir_selection(o):
    """'video suivante / precedente / selection video' : retour a la page de resultats (sortie du plein ecran puis
    bouton Precedent du navigateur), puis les numeros s'affichent pour en choisir une autre."""
    import ctypes
    import pyautogui
    pyautogui.FAILSAFE = False
    parler, log = o["parler"], o["log"]
    _fermer_overlay()
    h = ctypes.windll.user32.GetForegroundWindow()
    titre = o["titre"](h) or ""
    if not any(k in titre for k in ("Chrome", "Firefox", "Edge", "Opera", "Brave")):
        fen = o["fenetres_youtube"]()
        if not fen:
            parler("Je ne vois pas de page de vidéos ouverte, Virus.")
            return False
        o["premier_plan"](fen)
        titre = o["titre"](ctypes.windll.user32.GetForegroundWindow()) or ""
    with o["verrou"]:
        if "YouTube" in titre:
            pyautogui.press("esc")          # sort du plein ecran
            time.sleep(0.6)
        pyautogui.hotkey("alt", "left")      # page precedente
    log("Video : retour a la page de selection")
    time.sleep(3.0)
    return afficher(o)
