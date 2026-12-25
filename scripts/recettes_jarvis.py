# -*- coding: utf-8 -*-
"""Recettes par la voix : « donne-moi une recette de biscuits » -> Jarvis la dicte ; puis « ouvre la page » -> des recettes de ce plat dans le navigateur.
Ne modifie rien sur le PC. La recette est redigee par l'IA de secours de Jarvis (cle deja rangee sur le PC) ; le nom du fournisseur n'est jamais dit ni affiche."""
import re
import urllib.parse

_DEMANDE = re.compile(r"\brecettes?\b", re.I)
_VERBE = re.compile(r"\b(?:donne|dis|dicte|propose|cherche|trouve|lis|affiche|montre|ouvre|ouvres|c'est quoi|quelle est|quelles sont|je (?:veux|voudrais)|comment (?:faire|fait[- ]on|on fait|pr[ée]parer|cuisiner))\b", re.I)
_PLAT = re.compile(r"\brecettes?\s+(?:des|du|de la|de l'|de|d'|d’|pour|aux?|à la|a la|à l'|a l')\s*(.+)$", re.I)


_VEUT_PAGE = re.compile(r"\b(?:ouvr\w*|affich\w*|montr\w*|la page|le lien|la source)\b", re.I)
_FIN = re.compile(r"\s+(?:et|puis)\s+(?:ouvre|ouvres|affiche|montre)\w*.*$|\s+(?:dans|sur)\s+(?:mon|ton|le|ce)\s+navigateur.*$", re.I)


def veut_page(demande):
    """True si la phrase demande la PAGE (affiche-moi la page de la recette...), pas seulement la recette dictee."""
    return bool(_VEUT_PAGE.search(str(demande or "")))


def extraire_plat(demande):
    """« donne-moi une recette de biscuits au chocolat » -> « biscuits au chocolat » ; '' si on ne comprend pas."""
    t = _FIN.sub("", str(demande or "").strip(" ,.!?;:"))
    m = _PLAT.search(t)
    if m:
        plat = m.group(1)
    else:
        m = re.search(r"\bcomment\s+(?:faire|fait[- ]on|on fait|pr[ée]parer|cuisiner)\s+(?:des?|du|de la|de l'|d'|un|une|les?|la|l')?\s*(.+)$", t, re.I)
        plat = m.group(1) if m else ""
    plat = re.sub(r"\b(?:s'il (?:te|vous) pla[iî]t|stp|maintenant|rapidement|simple|facile)\b", " ", plat, flags=re.I)
    return re.sub(r"\s+", " ", plat).strip(" ,.!?;:")


def est_demande_recette(demande):
    t = str(demande or "")
    if re.match(r"^\s*(?:lanc|ferm|supprim|cr[ée]e|efface)\w*", t, re.I):
        return False
    return bool(_DEMANDE.search(t) and _VERBE.search(t) and extraire_plat(t))


def url_page(plat):
    """Page de secours quand aucune source n'a ete trouvee : des recettes de ce plat."""
    return "https://www.marmiton.org/recettes/recherche.aspx?aqt=" + urllib.parse.quote_plus(plat)


CONSIGNE = ("Tu es un cuisinier qui dicte une recette a voix haute, en francais. Donne : le nom du plat, la liste courte des ingredients avec les quantites, "
            "puis les etapes en phrases courtes (temps et temperature du four). Pas de liste a puces, pas de symboles, pas de mise en forme, "
            "pas de lien. Au total 8 a 12 phrases au maximum. N'invente aucun fait de sante.")


def _chercher_web(plat, log):
    """Cherche de vraies recettes sur internet (gratuit) : retient leurs pages et renvoie un texte d'appui pour rediger."""
    try:
        import gemini_api
        texte = gemini_api._recherche_web_ddgs("recette simple " + plat, log_fn=log)
        return texte or ""
    except Exception as e:
        log("Recettes : recherche web impossible :", type(e).__name__)
        return ""


def repondre(demande, parler, log=print, discuter=None, chercher=None, ouvrir=None):
    """Dicte la recette. True si une reponse a ete dite, False si rien n'a pu etre fait (Jarvis continue alors comme avant)."""
    import sources_jarvis
    plat = extraire_plat(demande)
    if not plat:
        return False
    if veut_page(demande):
        # il veut la PAGE : on cherche de vraies recettes, on retient leurs pages et on ouvre la premiere (pas de dictee)
        try:
            parler("Je cherche la page, un instant.")
            sources_jarvis.effacer()
            (chercher or _chercher_web)(plat, log)
            if not sources_jarvis._etat["urls"]:
                sources_jarvis.retenir([url_page(plat)], "recette " + plat)
            sources_jarvis.ouvrir_page("ouvre la page", parler, log, ouvrir=ouvrir)
        except Exception as e:
            log("Recettes : page impossible :", type(e).__name__)
            parler("Je n'arrive pas à ouvrir la page pour l'instant.")
        return True
    try:
        if discuter is None:
            import gemini_cle
            if not gemini_cle.lire_cle():
                return False
            discuter = gemini_cle.discuter
        parler("Je cherche ça, un instant.")
        sources_jarvis.effacer()
        appui = (chercher or _chercher_web)(plat, log)
        question = "Recette simple de %s." % plat
        if appui:
            question += "\n\nExtraits trouves sur internet (appuie-toi dessus, sans rien inventer) :\n" + appui[:2500]
        texte = discuter(question, CONSIGNE, max_tokens=900)
    except Exception as e:
        log("Recettes : recette impossible :", type(e).__name__)
        parler("Je n'arrive pas à trouver la recette pour l'instant.")
        return True
    texte = re.sub(r"https?://\S+", "", str(texte or ""))
    texte = re.sub(r"\s+", " ", texte).strip()
    if not texte:
        parler("Je n'ai pas trouvé de recette pour %s." % plat)
        return True
    if not sources_jarvis._etat["urls"]:
        sources_jarvis.retenir([url_page(plat)], "recette " + plat)      # pas de source trouvee : des recettes de ce plat
    parler(texte + " Dis « ouvre la page » pour voir la page d'où vient la recette.")
    return True
