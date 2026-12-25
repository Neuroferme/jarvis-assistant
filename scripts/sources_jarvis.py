# -*- coding: utf-8 -*-
"""Retient les pages internet d'ou vient la derniere reponse de Jarvis, pour « ouvre la page » / « ouvre le lien » / « ouvre la source ».
Ne modifie rien sur le PC : ouvre seulement une page dans le navigateur, et seulement si une reponse avec source vient d'etre donnee."""
import re
import time
import urllib.parse
import webbrowser

DUREE = 30 * 60
_etat = {"urls": [], "sujet": "", "t": 0.0, "demande": "", "td": 0.0}

_PAGE = re.compile(
    r"^(?:(?:s'il te pla[iî]t|stp)[\s,]+)?(?:ouvre|ouvres|affiche|montre|lance)(?:-moi)?\s+(?:moi\s+)?(?P<det>la |le |cette |les |ta |tes |toutes les |l')?"
    r"(?P<obj>pages?|liens?|sources?|sites?|recettes?|r[ée]ponses?|[çc]a|cela)"
    r"(?:\s+(?:de la (?:recette|r[ée]ponse)|de cette (?:recette|r[ée]ponse)|de ta (?:recette|r[ée]ponse)|correspondante?s?|(?:d'o[uù]|o[uù]) (?:tu|il) (?:l')?(?:as|a) trouv[ée]\w*(?:\s+[çc]a|\s+cela|\s+la recette)?|de [çc]a|de cela|web|internet))?"
    r"(?:\s+s'il te pla[iî]t)?$", re.I)


def retenir(urls, sujet=""):
    propres = []
    for u in urls or []:
        u = str(u or "").strip()
        if re.match(r"https?://", u, re.I) and u not in propres:
            propres.append(u)
    if propres:
        _etat["urls"], _etat["sujet"], _etat["t"] = propres[:5], str(sujet or ""), time.time()


def effacer():
    _etat.update(urls=[], sujet="", t=0.0, demande="", td=0.0)


_ACTION = re.compile(r"^(?:ouvr|lanc|ferm|met+s?\b|joue|arr[êe]t|stop|baisse|monte|activ|d[ée]sactiv|cr[ée]e|supprim|[ée]teins|efface|cherche sur|ajoute|enregistre|r[ée]gle|passe|va\b)", re.I)


def noter_demande(demande):
    """Retient la derniere question posee (pas les ordres) : « ouvre la page » peut alors montrer une recherche sur ce sujet, meme sans source precise."""
    t = str(demande or "").strip(" ,.!?;:")
    if len(t.split()) >= 3 and not _ACTION.match(t) and not _PAGE.match(t):
        _etat["demande"], _etat["td"] = t, time.time()


def _recherche(demande):
    return "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(demande)


def est_demande_page(demande, maintenant=None):
    """True seulement si une reponse avec source vient d'etre donnee et que la phrase est bien « ouvre la page / le lien / la source »."""
    maintenant = time.time() if maintenant is None else maintenant
    frais = (_etat["urls"] and maintenant - _etat["t"] <= DUREE) or (_etat["demande"] and maintenant - _etat["td"] <= DUREE)
    if not frais:
        return False
    return bool(_PAGE.match(str(demande or "").strip(" ,.!?;:")))


def ouvrir_page(demande, parler, log=print, ouvrir=None, maintenant=None):
    maintenant = time.time() if maintenant is None else maintenant
    urls = _etat["urls"] if (_etat["urls"] and maintenant - _etat["t"] <= DUREE and _etat["t"] >= _etat["td"]) else []
    if not urls:
        if not (_etat["demande"] and maintenant - _etat["td"] <= DUREE):
            return False
        urls, sujet = [_recherche(_etat["demande"])], _etat["demande"]     # pas de source precise : recherche sur la question posee
    else:
        sujet = _etat["sujet"]
    plusieurs = bool(re.search(r"\b(?:les pages|les liens|toutes les|les sources|les sites)\b", str(demande or ""), re.I))
    a_ouvrir = urls[:3] if plusieurs else urls[:1]
    try:
        for u in a_ouvrir:
            (ouvrir or webbrowser.open)(u)
        log("Sources : %d page(s) ouverte(s) pour : %s" % (len(a_ouvrir), sujet[:60]))
        parler("Voilà, j'ouvre la page dans ton navigateur." if len(a_ouvrir) == 1 else "Voilà, j'ouvre les pages dans ton navigateur.")
    except Exception as e:
        log("Sources : ouverture impossible :", type(e).__name__)
        parler("Je n'arrive pas à ouvrir le navigateur.")
    return True


_PAGE_SUJET = re.compile(
    r"^(?:(?:s'il te pla[iî]t|stp)[\s,]+)?(?:ouvre|ouvres|affiche|montre)(?:-moi)?\s+(?:moi\s+)?(?:la page|le lien|la source|les pages|les liens)\s+"
    r"(?:de la |de l'|de l’|du |des |de |d'|d’|sur |concernant |pour )\s*(?P<s>.+?)(?:\s+s'il te pla[iî]t)?$", re.I)
_FIN_SUJET = re.compile(r"\s+(?:dans|sur)\s+(?:mon|ton|le|ce)\s+navigateur.*$", re.I)


def ouvrir_sujet(demande, parler, log=print, ouvrir=None):
    """« ouvre-moi la page de X » sans reponse recente : ouvre une recherche sur X. True si c'etait une telle demande."""
    t = _FIN_SUJET.sub("", str(demande or "").strip(" ,.!?;:"))
    m = _PAGE_SUJET.match(t)
    if not m or len(m.group("s").strip()) < 3:
        return False
    sujet = m.group("s").strip(" ,.!?;:")
    try:
        (ouvrir or webbrowser.open)(_recherche(sujet))
        log("Sources : recherche ouverte pour : %s" % sujet[:60])
        parler("Voilà, j'ouvre une page sur ça dans ton navigateur.")
    except Exception as e:
        log("Sources : ouverture impossible :", type(e).__name__)
        parler("Je n'arrive pas à ouvrir le navigateur.")
    return True


_SITE_DIRECT = re.compile(
    r"^(?:(?:s'il te pla[iî]t|stp)[\s,]+)?(?:ouvre|ouvres|affiche|montre|lance)(?:-moi)?\s+(?:moi\s+)?(?:la page|le site|le lien|la source)\s+(?P<s>[^\s].*?)(?:\s+s'il te pla[iî]t)?$", re.I)


def ouvrir_site_direct(demande, parler, log=print, ouvrir=None):
    """Dernier recours (aucun programme ni site connu) : « ouvre-moi la page SNCF » -> premier resultat de la recherche, dans le navigateur."""
    t = _FIN_SUJET.sub("", str(demande or "").strip(" ,.!?;:"))
    m = _SITE_DIRECT.match(t)
    if not m or len(m.group("s").strip()) < 2:
        return False
    sujet = m.group("s").strip(" ,.!?;:")
    try:
        (ouvrir or webbrowser.open)("https://duckduckgo.com/?q=" + urllib.parse.quote_plus("!ducky " + sujet))
        log("Sources : page ouverte (premier resultat) pour : %s" % sujet[:60])
        parler("Voilà, j'ouvre la page dans ton navigateur.")
    except Exception as e:
        log("Sources : ouverture impossible :", type(e).__name__)
        parler("Je n'arrive pas à ouvrir le navigateur.")
    return True
