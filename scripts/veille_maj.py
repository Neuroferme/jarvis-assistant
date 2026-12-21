# -*- coding: utf-8 -*-
"""Jarvis : surveille les fenetres de mise a jour de tes logiciels.
Quand une fenetre de mise a jour apparait (sur n'importe quel ecran), Jarvis te previent a voix haute et te demande
oui ou non. Il ne clique JAMAIS sans ta reponse. Oui -> bouton Oui/Installer ; Non -> bouton Non/Plus tard.
Ne marche que pour les vraies fenetres Windows avec des boutons (comme celle de Notepad++)."""
import ctypes
import ctypes.wintypes as wt
import os
import re
import threading
import time
import unicodedata

_etat = {"actif": False, "stop": False}
_u = ctypes.windll.user32
_k = ctypes.windll.kernel32

_RX_TITRE = re.compile(r"mise [àa] jour|update|updater|nouvelle version|new version", re.I)
_IGNORER = ("explorer.exe", "systemsettings.exe", "applicationframehost.exe", "svchost.exe", "musnotification.exe",
            "wuauclt.exe", "chrome.exe", "msedge.exe", "firefox.exe", "code.exe", "devenv.exe", "python.exe",
            "pythonw.exe", "windowsterminal.exe", "taskmgr.exe", "consent.exe")
_OUI = ("oui", "yes", "installer", "install", "mettre a jour", "update", "telecharger", "download", "ok")
_NON = ("non", "no", "plus tard", "later", "remind me later", "annuler", "cancel", "fermer", "close")


def _sa(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")


def _texte(h):
    n = _u.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 2)
    _u.GetWindowTextW(h, b, n + 1)
    return b.value


def _classe(h):
    b = ctypes.create_unicode_buffer(256)
    _u.GetClassNameW(h, b, 255)
    return b.value


def _exe(pid):
    h = _k.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        b = ctypes.create_unicode_buffer(1024)
        n = wt.DWORD(1024)
        if _k.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n)):
            return os.path.basename(b.value).lower()
    finally:
        _k.CloseHandle(h)
    return ""


CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def _fenetres():
    res = []

    def cb(h, _l):
        if _u.IsWindowVisible(h) and not _u.GetParent(h):
            res.append(h)
        return True
    _u.EnumWindows(CB(cb), 0)
    return res


def _boutons(h):
    res = []

    def cb(c, _l):
        if _classe(c).lower() == "button" and _u.IsWindowVisible(c):
            res.append((c, _sa(_texte(c)).replace("&", "").strip()))
        return True
    _u.EnumChildWindows(h, CB(cb), 0)
    return res


def _choisir(boutons, liste):
    for mot in liste:                       # d'abord le texte exact (ex. "Oui", pas "Oui en silence")
        for c, t in boutons:
            if t == mot:
                return c
    for mot in liste:
        for c, t in boutons:
            if t.startswith(mot) and "silence" not in t and "jamais" not in t and "never" not in t:
                return c
    return None


def _nom_logiciel(titre, exe):
    m = re.search(r"(?:mise [àa] jour|update)\s*(?:de|d'|of|for)?\s*(.+)$", titre, re.I)
    nom = (m.group(1) if m else "").strip(" :-")
    if len(nom) < 2 or len(nom) > 40:
        nom = os.path.splitext(exe)[0] or "un logiciel"
    return nom


def _traiter(h, o):
    parler, log = o["parler"], o["log"]
    titre = _texte(h)
    pid = wt.DWORD()
    _u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    exe = _exe(pid.value)
    bts = _boutons(h)
    nom = _nom_logiciel(titre, exe)
    log("MAJ : fenetre", repr(titre), "-", exe, "- boutons :", [t for _c, t in bts])
    rep = o["demander"]("Virus, il y a une mise à jour pour %s. Tu veux que je la fasse ?" % nom, 60)
    if rep == "oui":
        b = _choisir(bts, _OUI)
        what = "oui"
    elif rep == "non":
        b = _choisir(bts, _NON)
        what = "non"
    else:
        parler("Je laisse la fenêtre comme ça, Virus.")
        return
    if not b:
        parler("Je ne trouve pas le bouton, Virus. Clique toi-même sur la fenêtre.")
        return
    _u.SendMessageW(b, 0xF5, 0, 0)          # BM_CLICK : clic sur le bouton
    log("MAJ : bouton clique pour", what)
    time.sleep(2.0)
    if what == "oui":
        parler("C'est lancé, Virus." if not _u.IsWindowVisible(h) else "J'ai cliqué sur Oui, Virus.")
    else:
        parler("D'accord, je ne la fais pas.")


def _boucle(o):
    log = o["log"]
    vues = set(_fenetres())                  # les fenetres deja la au depart ne comptent pas
    moi = os.getpid()
    log("MAJ : surveillance des mises a jour demarree")
    while not _etat["stop"]:
        time.sleep(2.5)
        try:
            for h in _fenetres():
                if h in vues:
                    continue
                vues.add(h)
                titre = _texte(h)
                if not titre or not _RX_TITRE.search(titre):
                    continue
                pid = wt.DWORD()
                _u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == moi:
                    continue
                exe = _exe(pid.value)
                if exe in _IGNORER:
                    log("MAJ : fenetre ignoree (programme exclu) :", repr(titre), exe)
                    continue
                time.sleep(0.8)              # laisse la fenetre finir de s'afficher
                if len(_boutons(h)) < 2:
                    log("MAJ : fenetre ignoree (pas de boutons Windows classiques) :", repr(titre), exe)
                    continue
                _traiter(h, o)
        except Exception as e:
            log("MAJ : erreur", repr(e))
    _etat["actif"] = False
    log("MAJ : surveillance arretee")


def demarrer(o):
    if _etat["actif"]:
        return False
    _etat["actif"] = True
    _etat["stop"] = False
    threading.Thread(target=_boucle, args=(o,), name="veille_maj", daemon=True).start()
    return True


def arreter():
    _etat["stop"] = True
