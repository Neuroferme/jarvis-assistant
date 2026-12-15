import os, re, time, ctypes, threading, pyautogui
from base_erreurs import identifier_erreur_connue, appliquer_reparation_connue

_probleme_en_attente = {"description": "", "expire_a": 0.0, "err_obj": None}
_user32 = ctypes.windll.user32
_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
_kernel32 = ctypes.windll.kernel32
_kernel32.OpenProcess.restype = ctypes.c_void_p
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
# programmes crees par Jarvis (dossier "Jarvis creation" du bureau) : leurs propres fenetres (message, avertissement...) ne sont PAS des erreurs Windows
_EXE_JARVIS = re.compile(r"\\jarvis cr[^\\]*\\")

def _exe_de_fenetre(hwnd):
    """Chemin (en minuscules) du programme qui possede cette fenetre, ou '' si on ne peut pas le savoir."""
    try:
        pid = ctypes.c_ulong(0)
        _user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        h = _kernel32.OpenProcess(0x1000, False, pid.value)      # lecture seule du nom du programme
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = ctypes.c_ulong(1024)
            if _kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(n)):
                return buf.value.lower()
        finally:
            _kernel32.CloseHandle(h)
    except Exception:
        pass
    return ""


def _tous_les_titres_windows():
    titres = []
    def _cb(hwnd, _):
        if _user32.IsWindowVisible(hwnd):
            if _EXE_JARVIS.search(_exe_de_fenetre(hwnd)):
                return True                      # fenetre d'un programme cree par Jarvis : on l'ignore
            n = _user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                _user32.GetWindowTextW(hwnd, buf, n + 1)
                val = buf.value.strip()
                if val:
                    titres.append(val)
        return True
    cb_ref = _WNDENUMPROC(_cb)
    _user32.EnumWindows(cb_ref, 0)
    return titres

# fenetres que la vigie ne doit JAMAIS signaler ni fermer (navigateurs, outils, Jarvis...)
PROTEGES = ("firefox", "mozilla", "chrome", "edge", "youtube", "claude", "discord", "unity",
            "lm studio", "jarvis", "visual studio", "explorateur", "task manager", "gestionnaire des t")


def probleme_en_attente_actif():
    return time.time() < _probleme_en_attente["expire_a"] and bool(_probleme_en_attente["description"])

def chercher_probleme_actuel():
    """Cherche maintenant une fenetre d'erreur ouverte (sans attendre la vigie). Renvoie True si trouvee."""
    try:
        for titre in _tous_les_titres_windows():
            if any(x in titre.lower() for x in PROTEGES):
                continue
            err = identifier_erreur_connue(titre)
            if err:
                _probleme_en_attente["description"] = titre
                _probleme_en_attente["err_obj"] = err
                _probleme_en_attente["expire_a"] = time.time() + 240
                return True
    except Exception:
        pass
    return False


def fermer_fenetre(titre):
    """Ferme (proprement, WM_CLOSE) la fenetre dont le titre est exactement ce texte. Ne touche a rien d'autre."""
    n_fermees = 0
    cible = (titre or "").strip().lower()
    if not cible:
        return 0

    def _cb(hwnd, _):
        nonlocal n_fermees
        n = _user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            _user32.GetWindowTextW(hwnd, buf, n + 1)
            t = buf.value.strip().lower()
            if t == cible and not any(x in t for x in PROTEGES):
                _user32.PostMessageW(hwnd, 0x0010, 0, 0)
                n_fermees += 1
        return True
    cb_ref = _WNDENUMPROC(_cb)
    _user32.EnumWindows(cb_ref, 0)
    return n_fermees


def resoudre_probleme_en_attente(parler):
    desc = _probleme_en_attente["description"]
    err_obj = _probleme_en_attente.get("err_obj")
    _probleme_en_attente["expire_a"] = 0.0
    if not desc:
        parler("Il n'y a plus de problème en attente, Virus.")
        return
    if err_obj:
        msg = appliquer_reparation_connue(err_obj, desc)
        parler(msg)

def demarrer_vigie_ecrans(parler):
    def boucle():
        deja_signales = set()
        while True:
            time.sleep(0.25)
            try:
                titres = _tous_les_titres_windows()
                deja_signales = {x for x in deja_signales if x in titres}
                for titre in titres:
                    tl = titre.lower()
                    if any(x in tl for x in PROTEGES):
                        continue
                    err = identifier_erreur_connue(titre)
                    if err and titre not in deja_signales:
                        deja_signales.add(titre)
                        _probleme_en_attente["description"] = titre
                        _probleme_en_attente["err_obj"] = err
                        _probleme_en_attente["expire_a"] = time.time() + 240
                        threading.Thread(target=parler, args=(f"Virus, je vois un problème : {err['nom']}. Tu veux que je le règle ?",), daemon=True).start()
                        break
            except Exception:
                pass
    threading.Thread(target=boucle, daemon=True).start()
