# -*- coding: utf-8 -*-
"""Règle : le nom « Jarvis » est réservé au système et au concepteur. Personne d'autre ne peut le donner à son assistant."""
import unicodedata, re

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "y": "i", "!": "i", "|": "i"})


def _normaliser(nom):
    s = unicodedata.normalize("NFD", nom.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.translate(_LEET)
    s = re.sub(r"[^a-z]", "", s)          # enlève espaces, points, tirets (J.A.R.V.I.S, jar vis...)
    return re.sub(r"(.)\1+", r"\1", s)     # jarviiis -> jarvis


def nom_reserve(nom):
    return "jarvi" in _normaliser(nom)


def verifier_nom_assistant(nom, est_concepteur=False):
    """-> (ok, message)"""
    nom = (nom or "").strip()
    if not nom:
        return False, "Choisis un nom pour ton assistant."
    if nom_reserve(nom) and not est_concepteur:
        return False, "Ce nom est réservé au système. Choisis un autre nom pour ton assistant."
    return True, ""


if __name__ == "__main__":
    for n in ["Jarvis", "jarvis2", "J.A.R.V.I.S", "Jarvis IA", "JARVYS", "j4rv1s", "jar vis", "Jarviiis", "Léo", "Lozpad", "Max"]:
        print(n, verifier_nom_assistant(n)[0], verifier_nom_assistant(n, True)[0])
