# -*- coding: utf-8 -*-
"""
Avatar Jarvis - ONDE QUANTIQUE bleue (sans carte graphique, sans attente)

Meme protocole que l'avatar MuseTalk, donc Jarvis n'a rien a changer :
- Jarvis depose audio_<id>.mp3 et ecrit requete_id.txt
- cet avatar mesure le volume de la voix (quelques centiemes de seconde) puis ecrit pret_a_jouer.txt
- pendant la lecture (lecture_en_cours.txt = "id|heure"), les anneaux et l'onde bougent avec le volume
- signal de vie : avatar_etat.txt
Tout est ecrit dans avatar_log.txt
"""
import os
import sys
import ctypes
from ctypes import wintypes

# --- une seule instance (meme nom que l'avatar visage : un seul avatar a la fois) ------------
_kernel32 = ctypes.windll.kernel32
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_mutex_handle = _kernel32.CreateMutexW(None, False, "Global\\JarvisMuseTalkAvatarMutex")
if _kernel32.GetLastError() == 183:
    sys.exit(0)

import time
import uuid
import shutil
import threading
import traceback

import cv2
import numpy as np
import tkinter as tk
from PIL import Image, ImageTk

DOSSIER_AVATAR = r"{{AVATAR}}"
REQUETE_ID = os.path.join(DOSSIER_AVATAR, "requete_id.txt")
PRET_ID = os.path.join(DOSSIER_AVATAR, "pret_a_jouer.txt")
LECTURE_FILE = os.path.join(DOSSIER_AVATAR, "lecture_en_cours.txt")
AVATAR_ETAT = os.path.join(DOSSIER_AVATAR, "avatar_etat.txt")
LOG_FILE = os.path.join(DOSSIER_AVATAR, "avatar_log.txt")
# Fichier "masquer_avatar.txt" : tant qu'il existe (et a moins de 30 min), l'avatar disparait
# (utile quand Claude prend la main sur le PC). On le supprime -> l'avatar revient.
MASQUE_FILE = os.path.join(DOSSIER_AVATAR, "masquer_avatar.txt")
MASQUE_MAX_S = 1800
ETAT_FILE = r"{{INSTALL}}\etat_jarvis.txt"
FPS = 25
LARGEUR, HAUTEUR = 240, 300

# couleurs (BGR)
FOND = (20, 11, 5)          # bleu nuit
CYAN = (255, 229, 0)        # cyan quantique
BLEU = (255, 140, 20)
AMBRE = (3, 183, 255)       # quand Jarvis ecoute
NOM = "JARVIS"
COUL_HEX = "#00e5ff"        # couleur principale (texte de la barre)


def _reglages_perso():
    """Nom de l'assistant et couleur choisie, dans reglages_assistant.json (a cote du fichier d'etat). Sans fichier : bleu cyan."""
    global NOM, COUL_HEX, CYAN, BLEU
    try:
        import json, re, colorsys
        with open(os.path.join(os.path.dirname(ETAT_FILE), "reglages_assistant.json"), encoding="utf-8") as f:
            d = json.load(f)
        n = str(d.get("nom_assistant") or "").strip()
        if n:
            NOM = n.upper()
        h = str(d.get("couleur_avatar") or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", h):
            r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
            COUL_HEX = h.lower()
            CYAN = (b, g, r)
            hh, ss, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            r2, g2, b2 = colorsys.hsv_to_rgb((hh - 0.07) % 1.0, min(1.0, ss * 1.05), vv)     # 2e teinte, voisine de la 1re
            BLEU = (int(b2 * 255), int(g2 * 255), int(r2 * 255))
    except Exception:
        pass


_reglages_perso()

_verrou_log = threading.Lock()


def log(*args):
    msg = time.strftime("%H:%M:%S ") + " ".join(str(a) for a in args)
    try:
        print(msg, flush=True)
    except Exception:
        pass
    try:
        with _verrou_log:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
    except Exception:
        pass


def lire_fichier(chemin):
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeError):
        return ""


def ecrire_atomique(chemin, contenu):
    dossier = os.path.dirname(chemin)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    tmp = chemin + "." + uuid.uuid4().hex + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(contenu))
    os.replace(tmp, chemin)


# ----------------------------------------------------------------------------
# VOLUME DE LA VOIX : une valeur entre 0 et 1,3 pour chaque image (25 par seconde)
# ----------------------------------------------------------------------------
def charger_audio(chemin):
    try:
        import librosa
        y, sr = librosa.load(chemin, sr=16000, mono=True)
        return y, sr
    except Exception as e1:
        try:
            import soundfile as sf
            y, sr = sf.read(chemin, dtype="float32")
            if y.ndim > 1:
                y = y.mean(axis=1)
            return y, sr
        except Exception as e2:
            raise RuntimeError("lecture audio impossible (%s | %s)" % (e1, e2))


def enveloppe_audio(chemin):
    y, sr = charger_audio(chemin)
    pas = max(1, int(sr // FPS))
    n = int(len(y) // pas) + 1
    y = np.pad(y, (0, n * pas - len(y)))
    rms = np.sqrt(np.mean(y.reshape(n, pas) ** 2, axis=1))
    ref = max(0.02, float(np.percentile(rms, 95)))
    return np.clip(rms / ref, 0.0, 1.3).astype(np.float32)


# ----------------------------------------------------------------------------
# DESSIN
# ----------------------------------------------------------------------------
_TH = np.linspace(0, 2 * np.pi, 180, endpoint=False)
_RNG = np.random.RandomState(7)
_PARTICULES = [(_RNG.uniform(0, 2 * np.pi), _RNG.uniform(30, 112), _RNG.uniform(0.2, 0.9)) for _ in range(34)]


def dessiner(t, amp, couleur=CYAN):
    """Image BGR (HAUTEUR x LARGEUR) : anneaux quantiques + onde radio, qui vibrent avec 'amp' (0 a 1,3)."""
    cx, cy = LARGEUR // 2, HAUTEUR // 2 - 6
    net = np.zeros((HAUTEUR, LARGEUR, 3), np.uint8)

    # anneaux deformes par des vagues
    for k in range(6):
        r0 = 30 + k * 13
        a = (0.03 + 0.095 * min(amp, 1.0)) * (1 + 0.15 * k)
        ph = t * (0.7 + 0.22 * k) * (1 if k % 2 == 0 else -1)
        rr = r0 * (1 + a * (np.sin(3 * _TH + ph) + 0.6 * np.sin(5 * _TH - 1.7 * ph) + 0.35 * np.sin(8 * _TH + 0.9 * ph)))
        pts = np.stack([cx + rr * np.cos(_TH), cy + rr * np.sin(_TH)], axis=1).astype(np.int32)
        clarte = 1.0 - k * 0.11
        col = tuple(int(c * clarte) for c in (couleur if k % 2 == 0 else BLEU))
        cv2.polylines(net, [pts.reshape(-1, 1, 2)], True, col, 1, cv2.LINE_AA)

    # onde radio horizontale
    xs = np.arange(0, LARGEUR, 2)
    fenetre = np.sin(np.pi * xs / (LARGEUR - 1)) ** 1.4
    ampl = 4 + amp * 58
    ys = cy + fenetre * ampl * (0.55 * np.sin(xs * 0.13 + t * 3.3) + 0.3 * np.sin(xs * 0.27 - t * 4.7) + 0.4 * np.sin(xs * 0.06 + t * 1.9))
    pts2 = np.stack([xs, ys], axis=1).astype(np.int32)
    cv2.polylines(net, [pts2.reshape(-1, 1, 2)], False, (255, 255, 235), 1, cv2.LINE_AA)

    # particules qui tournent autour
    for ang, rayon, vitesse in _PARTICULES:
        a2 = ang + t * vitesse * 0.5
        r2 = rayon * (1 + 0.10 * amp * np.sin(t * 2 + ang * 3))
        x, y = int(cx + r2 * np.cos(a2)), int(cy + r2 * np.sin(a2) * 0.95)
        cv2.circle(net, (x, y), 1, couleur, -1, cv2.LINE_AA)

    # noyau lumineux
    cv2.circle(net, (cx, cy), int(4 + amp * 7), (255, 255, 255), -1, cv2.LINE_AA)
    cv2.circle(net, (cx, cy), int(9 + amp * 12), couleur, 1, cv2.LINE_AA)

    # la lueur est calculee en demi-resolution : meme rendu, 3 a 4 fois moins de travail pour le processeur
    petit = cv2.resize(net, (LARGEUR // 2, HAUTEUR // 2), interpolation=cv2.INTER_AREA)
    lueur = cv2.addWeighted(cv2.GaussianBlur(petit, (0, 0), 1.5), 1.0, cv2.GaussianBlur(petit, (0, 0), 4.5), 1.1, 0)
    lueur = cv2.resize(lueur, (LARGEUR, HAUTEUR), interpolation=cv2.INTER_LINEAR)
    img = np.full((HAUTEUR, LARGEUR, 3), FOND, np.uint8)
    img = cv2.add(img, lueur)
    img = cv2.add(img, net)
    return img


# ----------------------------------------------------------------------------
_DIAG = {"last": None, "t0": time.time(), "n": 0, "pire": 0.0, "amin": 9.0, "amax": 0.0}


# --- premier plan permanent + disparition quand la souris approche -------------------
MARGE_CACHE = 90     # pixels : la souris est a moins de ca du cadre -> l'avatar disparait
MARGE_RETOUR = 150   # pixels : la souris est a plus de ca -> l'avatar revient (evite le clignotement)
_u32 = ctypes.windll.user32
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_u32.GetParent.argtypes = [wintypes.HWND]
_u32.GetParent.restype = wintypes.HWND
_u32.IsIconic.argtypes = [wintypes.HWND]
_u32.IsWindowVisible.argtypes = [wintypes.HWND]
_u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
_u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]


class FenetreAvatarOnde:
    def __init__(self):
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#050b14")
        sw = ctypes.windll.user32.GetSystemMetrics(0)
        self.root.geometry("%dx%d+%d+18" % (LARGEUR, HAUTEUR + 24, sw - LARGEUR - 18))

        self.lbl = tk.Label(self.root, bg="#050b14", bd=1, relief="solid")
        self.lbl.pack(fill="both", expand=True)
        self.bar = tk.Label(self.root, text=NOM + " \u2022 ONDE QUANTIQUE", bg="#071322", fg=COUL_HEX, font=("Consolas", 8, "bold"))
        self.bar.pack(fill="x")
        self._texte_barre = ""
        self.lbl.bind("<Button-1>", self._start_drag)
        self.lbl.bind("<B1-Motion>", self._drag)

        self.t0 = time.time()
        self.amp = 0.0
        self._dernier_battement = 0.0
        self._etat_cache = "repos"
        self._etat_cache_t = 0.0
        self.enveloppes = {}
        self.verrou = threading.Lock()

        # --- fermeture : liee a Jarvis (le PID de Jarvis est donne au lancement) ---
        self._jarvis_h = None
        try:
            if len(sys.argv) > 1 and sys.argv[1].isdigit():
                h = _kernel32.OpenProcess(0x00100000, False, int(sys.argv[1]))   # SYNCHRONIZE
                if h:
                    self._jarvis_h = h
                    log("Avatar : lie a Jarvis (PID %s), se fermera avec lui." % sys.argv[1])
                else:
                    log("Avatar : Jarvis (PID %s) introuvable, pas de fermeture automatique." % sys.argv[1])
        except Exception:
            log("Avatar : liaison avec Jarvis impossible :", traceback.format_exc())
        self.bar.bind("<Double-Button-1>", self._double_clic)
        self.root.after(2000, self._surveiller_jarvis)

        self._hwnd = None
        self._cache = False      # True = cachee parce que la souris est proche
        self._masque_pc = False  # True = cachee parce que masquer_avatar.txt existe
        self._t_masque = 0.0
        self._t_devant = 0.0
        self.root.after(400, self._preparer_fenetre)
        self.root.after(500, self._surveiller_souris)

        threading.Thread(target=self._boucle_generation, name="avatar-volume", daemon=True).start()
        log("Fenetre avatar (onde quantique) prete.")
        self.animer()
        self.root.mainloop()

    def _start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def _drag(self, e):
        self.root.geometry("+%d+%d" % (self.root.winfo_x() + e.x - self._dx, self.root.winfo_y() + e.y - self._dy))

    # --- fermeture ----------------------------------------------------------------------
    def _jarvis_vivant(self):
        """True = Jarvis tourne, False = Jarvis arrete, None = on ne sait pas."""
        if not self._jarvis_h:
            return None
        try:
            return _kernel32.WaitForSingleObject(self._jarvis_h, 0) == 0x102   # WAIT_TIMEOUT = toujours en vie
        except Exception:
            return None

    def _surveiller_jarvis(self):
        if self._jarvis_vivant() is False:
            log("Avatar : Jarvis est arrete, l'avatar se ferme.")
            self.root.destroy()
            return
        self.root.after(2000, self._surveiller_jarvis)

    def _double_clic(self, e=None):
        if self._jarvis_vivant() is True:
            return                                   # Jarvis tourne : impossible de fermer l'avatar
        log("Avatar : ferme par double-clic (Jarvis arrete).")
        self.root.destroy()

    # --- premier plan permanent ------------------------------------------------------
    def _preparer_fenetre(self):
        """Fenetre toujours devant, sans jamais prendre le focus (donc sans gener ce que tu tapes)."""
        try:
            self.root.update_idletasks()
            h = _u32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            self._hwnd = h
            # TOOLWINDOW (pas dans Alt+Tab) + NOACTIVATE (ne vole jamais le focus) + TOPMOST
            st = _u32.GetWindowLongW(h, -20)
            _u32.SetWindowLongW(h, -20, st | 0x00000080 | 0x08000000 | 0x00000008)
            self._poser_devant()
            log("Avatar : premier plan permanent actif.")
        except Exception:
            log("Avatar : premier plan impossible :", traceback.format_exc())

    def _poser_devant(self):
        # HWND_TOPMOST = -1 ; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        _u32.SetWindowPos(self._hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    # --- disparition quand la souris approche -----------------------------------------
    def _surveiller_souris(self):
        try:
            h = self._hwnd
            if h:
                now0 = time.time()
                if now0 - self._t_masque > 0.3:              # on regarde le fichier 3 fois par seconde
                    self._t_masque = now0
                    try:
                        veut = os.path.exists(MASQUE_FILE) and (now0 - os.path.getmtime(MASQUE_FILE)) < MASQUE_MAX_S
                    except Exception:
                        veut = False
                    if veut and not self._masque_pc:
                        _u32.ShowWindow(h, 0)
                        self._masque_pc = True
                        log("Avatar : masque (masquer_avatar.txt).")
                    elif not veut and self._masque_pc:
                        self._masque_pc = False
                        self._cache = False
                        _u32.ShowWindow(h, 4)
                        self._poser_devant()
                        log("Avatar : de retour.")
                if self._masque_pc:
                    self.root.after(100, self._surveiller_souris)
                    return
                pt = wintypes.POINT()
                _u32.GetCursorPos(ctypes.byref(pt))
                r = wintypes.RECT()
                _u32.GetWindowRect(h, ctypes.byref(r))
                marge = MARGE_RETOUR if self._cache else MARGE_CACHE
                pres = (r.left - marge <= pt.x <= r.right + marge) and (r.top - marge <= pt.y <= r.bottom + marge)
                maj = _u32.GetAsyncKeyState
                if maj(0x10) & 0x8000:                      # Maj enfonce : l'avatar reste, pour pouvoir le deplacer
                    pres = False
                elif (maj(0x01) & 0x8000) and not self._cache:   # glisse en cours : on ne le cache pas
                    pres = False
                if pres and not self._cache:
                    _u32.ShowWindow(h, 0)                    # SW_HIDE
                    self._cache = True
                elif not pres and self._cache:
                    _u32.ShowWindow(h, 4)                    # SW_SHOWNOACTIVATE
                    self._cache = False
                    self._poser_devant()
                if not self._cache:
                    now = time.time()
                    if _u32.IsIconic(h):                     # jamais reduit
                        _u32.ShowWindow(h, 9)                # SW_RESTORE
                    elif not _u32.IsWindowVisible(h):
                        _u32.ShowWindow(h, 4)
                    if now - self._t_devant > 0.25:          # on se remet devant 4 fois par seconde
                        self._t_devant = now
                        self._poser_devant()
        except Exception:
            pass
        self.root.after(40, self._surveiller_souris)

    # --- thread : mesure du volume de chaque phrase ---------------------------------
    def _boucle_generation(self):
        dernier_id = lire_fichier(REQUETE_ID)
        while True:
            try:
                identifiant = lire_fichier(REQUETE_ID)
                if identifiant and identifiant != dernier_id:
                    dernier_id = identifiant
                    self._traiter(identifiant)
            except Exception:
                log("Erreur boucle :", traceback.format_exc())
            time.sleep(0.02)

    def _traiter(self, identifiant):
        audio = os.path.join(DOSSIER_AVATAR, "audio_" + identifiant + ".mp3")
        tmp = os.path.join(DOSSIER_AVATAR, "tmp_gen_" + identifiant + ".mp3")
        try:
            copie_ok = False
            for _ in range(30):
                try:
                    shutil.copy2(audio, tmp)
                    copie_ok = True
                    break
                except FileNotFoundError:
                    break
                except PermissionError:
                    time.sleep(0.05)
            if not copie_ok:
                log("Audio introuvable pour", identifiant[:8])
                return
            t0 = time.perf_counter()
            env = enveloppe_audio(tmp)
            with self.verrou:
                self.enveloppes[identifiant] = env
                while len(self.enveloppes) > 8:
                    self.enveloppes.pop(next(iter(self.enveloppes)))
            log("Phrase %s : volume mesure (%d images) en %.2f s" % (identifiant[:8], len(env), time.perf_counter() - t0))
        except Exception:
            log("Erreur mesure du volume :", traceback.format_exc())
            # la voix ne doit jamais attendre : on met une onde douce a la place
            with self.verrou:
                self.enveloppes[identifiant] = (0.45 + 0.25 * np.sin(np.arange(250) * 0.5)).astype(np.float32)
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            try:
                ecrire_atomique(PRET_ID, identifiant)   # toujours : la voix ne doit jamais attendre pour rien
            except Exception:
                pass

    # --- affichage ---------------------------------------------------------------
    def _barre(self, texte, couleur):
        if texte != self._texte_barre:
            self._texte_barre = texte
            self.bar.config(text=texte, fg=couleur)

    def _battement(self, now):
        if now - self._dernier_battement > 0.8:
            self._dernier_battement = now
            try:
                ecrire_atomique(AVATAR_ETAT, "actif|%f" % now)
            except Exception:
                pass

    def animer(self):
        now = time.time()
        self._battement(now)
        t = now - self.t0

        if now - self._etat_cache_t > 0.25:
            self._etat_cache_t = now
            self._etat_cache = lire_fichier(ETAT_FILE) or "repos"
        etat = self._etat_cache

        cible = 0.0
        parle = False
        lecture = lire_fichier(LECTURE_FILE)
        if "|" in lecture:
            try:
                identifiant, debut_ns_str = lecture.split("|", 1)
                with self.verrou:
                    env = self.enveloppes.get(identifiant)
                if env is not None:
                    index = max(0, int((time.perf_counter_ns() - int(debut_ns_str)) * FPS / 1_000_000_000))
                    if index < len(env):
                        cible = float(env[index])
                        parle = True
            except (ValueError, TypeError):
                pass

        # le volume monte vite, redescend doucement : les anneaux "respirent"
        if cible > self.amp:
            self.amp += (cible - self.amp) * 0.65
        else:
            self.amp += (cible - self.amp) * 0.22
        repos = 0.07 + 0.04 * np.sin(t * 1.3)
        amp = max(self.amp, repos)

        if parle:
            self._barre(NOM + " \u2022 PARLE", COUL_HEX)
            couleur = CYAN
        elif etat == "ecoute":
            self._barre(NOM + " \u2022 \u00c9COUTE", "#ffb703")
            couleur = AMBRE
        else:
            self._barre(NOM + " \u2022 ONDE QUANTIQUE", COUL_HEX)
            couleur = CYAN

        _a = time.perf_counter()
        rgb = cv2.cvtColor(dessiner(t, amp, couleur), cv2.COLOR_BGR2RGB)
        _b = time.perf_counter()
        imgtk = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.lbl.imgtk = imgtk
        self.lbl.configure(image=imgtk)
        _c = time.perf_counter()
        _DIAG["dess"] = _DIAG.get("dess", 0.0) + (_b - _a)
        _DIAG["aff"] = _DIAG.get("aff", 0.0) + (_c - _b)
        # mesure de fluidite (pour comprendre les saccades) : une ligne toutes les 10 s dans avatar_diag.txt
        try:
            d = _DIAG
            if d["last"]:
                d["pire"] = max(d["pire"], now - d["last"])
            d["last"] = now
            d["n"] += 1
            d["amin"], d["amax"] = min(d["amin"], amp), max(d["amax"], amp)
            if now - d["t0"] >= 10:
                ligne = "%s images/s=%.1f pire_ecart=%.0f ms amp_min=%.2f amp_max=%.2f etat=%s parle=%s dessin=%.1f ms affichage=%.1f ms\n" % (
                    time.strftime("%H:%M:%S"), d["n"] / (now - d["t0"]), d["pire"] * 1000, d["amin"], d["amax"], etat, parle,
                    d.get("dess", 0.0) * 1000 / max(1, d["n"]), d.get("aff", 0.0) * 1000 / max(1, d["n"]))
                chemin = os.path.join(os.path.dirname(ETAT_FILE), "avatar_diag.txt")
                if os.path.exists(chemin) and os.path.getsize(chemin) > 60000:
                    os.remove(chemin)
                with open(chemin, "a", encoding="utf-8") as f:
                    f.write(ligne)
                d.update(t0=now, n=0, pire=0.0, amin=9.0, amax=0.0, dess=0.0, aff=0.0)
        except Exception:
            pass
        self.root.after(max(1, 40 - int((time.time() - now) * 1000)), self.animer)


if __name__ == "__main__":
    try:    # horloge Windows precise (1 ms) : sans ca, les images arrivent par a-coups de 15 ms et les ondes tremblent
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass
    try:    # l'avatar passe avant la reconnaissance vocale quand le processeur est charge : plus de saccades
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000080)
    except Exception:
        pass
    try:
        log("=== Avatar onde quantique : demarrage ===")
        FenetreAvatarOnde()
    except Exception:
        log("ERREUR FATALE avatar :", traceback.format_exc())
        raise
