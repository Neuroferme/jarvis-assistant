# -*- coding: utf-8 -*-
"""
Jarvis - assistant vocal local (version corrigee)

Ce qui a change par rapport a l'ancienne version :
- plus de doublons (imports / fonctions copies 3 fois)
- la voix est geree par 2 threads : un PREPARATEUR (synthese vocale + demande a l'avatar)
  et un LECTEUR (lecture du son). Pendant qu'une phrase est lue, la suivante se prepare.
- aucune erreur silencieuse : tout est ecrit dans jarvis_log.txt (utile avec pythonw)
- un bip grave au demarrage si la voix n'a pas pu demarrer
- si l'avatar est absent, en pause ou trop lent, la voix sort quand meme
- chaque phrase a son propre fichier audio pour l'avatar (plus de melange entre phrases)
"""
import os
import collections
import re
import sys
import time
import queue
import ctypes
import shutil
import asyncio
import tempfile
import datetime
import threading
import subprocess
import traceback
import uuid
import base64
import winsound

# Jarvis passe apres l'avatar quand le processeur est charge (evite que les ondes tremblent)
try:
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
except Exception:
    pass
from collections import deque

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

LOG_FILE = r"{{INSTALL}}\jarvis_log.txt"

# ----------------------------------------------------------------------------
# REGLAGES PERSONNELS : nom de l'assistant et prenom de la personne (fichier reglages_assistant.json,
# a cote du journal). Sans fichier : Jarvis et Virus. L'installateur ecrira ce fichier pour chaque PC.
# ----------------------------------------------------------------------------
def _lire_reglages():
    import json
    r = {"nom_assistant": "Jarvis", "nom_utilisateur": "Virus", "variantes_nom": [], "liens": {}, "liens_definis": False}
    try:
        with open(os.path.join(os.path.dirname(LOG_FILE), "reglages_assistant.json"), encoding="utf-8") as f:
            d = json.load(f)
        for k in ("nom_assistant", "nom_utilisateur", "voix", "modele_discussion", "navigateur"):
            if isinstance(d.get(k), str) and d[k].strip():
                r[k] = d[k].strip()
        if isinstance(d.get("liens"), dict):      # liens perso : "musique", "streaming", et ce que la personne ajoute
            r["liens_definis"] = True
            r["liens"] = {str(k).strip().lower(): str(v).strip() for k, v in d["liens"].items() if str(v).strip()}
        if isinstance(d.get("variantes_nom"), list):
            r["variantes_nom"] = [str(v).strip() for v in d["variantes_nom"] if str(v).strip()]
    except Exception:
        pass
    return r

_REGLAGES = _lire_reglages()
NOM_IA = _REGLAGES["nom_assistant"]          # ce que la personne a choisi pour appeler son assistant
NOM_USER = _REGLAGES["nom_utilisateur"]      # comment l'assistant appelle la personne

# ----------------------------------------------------------------------------
# JOURNAL (indispensable avec pythonw : sinon les erreurs sont invisibles)
# ----------------------------------------------------------------------------
_verrou_log = threading.Lock()


_journal_recent = collections.deque(maxlen=500)   # (heure, texte) : sert a repondre a "que s'est-il passe ?"


def log(*args):
    msg = time.strftime("%H:%M:%S ") + " ".join(str(a) for a in args)
    try:
        _journal_recent.append((time.time(), msg[9:]))
    except Exception:
        pass
    try:
        print(msg, flush=True)
    except Exception:
        pass
    try:
        with _verrou_log:
            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
    except Exception:
        pass


# Si un module manque dans CE Python, on l'ecrit dans le journal (avant, le script mourait sans rien dire)
try:
    import numpy as np
    import sounddevice as sd
    import pygame
    import requests
    from faster_whisper import WhisperModel
except Exception:
    log("ERREUR : un module est introuvable pour ce Python :", sys.executable, "\n", traceback.format_exc())
    raise

# ----------------------------------------------------------------------------
# REGLAGES
# ----------------------------------------------------------------------------
class _ParakeetSTT:
    """Wrapper compatible WhisperModel utilisant NVIDIA Parakeet-TDT-0.6B-v3 (FR/EN natif, 0.15s)."""
    def __init__(self, fallback_whisper=None):
        import onnx_asr
        self.model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3")
        self.fallback = fallback_whisper

    def transcribe(self, audio_np, **kwargs):
        class _Seg:
            def __init__(self, txt):
                self.text = txt
        try:
            txt = self.model.recognize(audio_np, sample_rate=16000)
            if isinstance(txt, list):
                txt = " ".join(str(x) for x in txt)
            return [_Seg(str(txt or "").strip())], None
        except Exception as e:
            log("Parakeet erreur, repli Whisper :", e)
            if self.fallback is not None:
                return self.fallback.transcribe(audio_np, **kwargs)
            return [], None

LM_URL = "http://127.0.0.1:1234/v1/chat/completions"
LM_MODEL = _REGLAGES.get("modele_discussion") or "qwen3.5-4b"      # modele leger (2,7 Go) : laisse de la memoire video a l'avatar
LM_MODEL_SECOURS = "qwen2.5-7b-instruct"

VOIX = _REGLAGES.get("voix") or "fr-FR-HenriNeural"
VOIX_RATE = "-5%"
VOIX_PITCH = "-5Hz"
# Mots que la voix prononce mal : on change seulement l'ecriture envoyee a la voix (le journal garde le vrai texte).
# Les nombres avec des centaines (100, 900, 12900) : la voix dit « cents » avec le S (« sense ») ; on les ecrit nous-memes en lettres, avec « cent ».
_PRONONCIATION = ((re.compile(r"\bcents\b", re.I), "cent"), (re.compile(r"\bquatre-vingts\b", re.I), "quatre-vingt"))
_RE_NOMBRE_CENT = re.compile(r"(?<![\d.,])(\d{3,5})(?![\d]|[.,]\d)")


def _prononciation(texte):
    try:
        _nb = _module("performances_pc").nombre_fr
        texte = re.sub(r"(?<=\d)\s*%", " pour cent", texte)
        texte = _RE_NOMBRE_CENT.sub(lambda m: _nb(int(m.group(1))) if int(m.group(1)) % 1000 >= 100 else m.group(1), texte)
    except Exception:
        pass                                   # au pire : la voix lit les chiffres comme avant
    for _rx, _rep in _PRONONCIATION:
        texte = _rx.sub(_rep, texte)
    return texte

ETAT_FILE = r"{{INSTALL}}\etat_jarvis.txt"

DOSSIER_AVATAR = r"{{AVATAR}}"
REQUETE_ID = os.path.join(DOSSIER_AVATAR, "requete_id.txt")      # id de la phrase a animer
PRET_ID = os.path.join(DOSSIER_AVATAR, "pret_a_jouer.txt")       # id de la phrase dont les images sont pretes
LECTURE_FILE = os.path.join(DOSSIER_AVATAR, "lecture_en_cours.txt")  # "id|instant_de_debut_ns"
AVATAR_ETAT = os.path.join(DOSSIER_AVATAR, "avatar_etat.txt")    # "actif|heure" ecrit par l'avatar
AVATAR_PYTHON = os.path.join(DOSSIER_AVATAR, "venv", "Scripts", "pythonw.exe")
if not os.path.exists(AVATAR_PYTHON):      # autre PC : pas d'environnement a part, on prend le Python de l'assistant
    _pw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    AVATAR_PYTHON = _pw if os.path.exists(_pw) else sys.executable
AVATAR_SCRIPT = os.path.join(DOSSIER_AVATAR, os.environ.get("JARVIS_AVATAR_SCRIPT", "serveur_avatar_musetalk.py"))

ATTENTE_AVATAR_MAX = 9.0
PAUSE_SI_AVATAR_LENT = 30
AVATAR_ANIME = True           # mettre False pour une voix seule, sans animation de l'avatar
DECALAGE_LECTURE_MS = 0       # si les levres sont en AVANCE sur la voix : mettre une valeur positive (ex 40)
                              # si les levres sont en RETARD : mettre une valeur negative (ex -40)

PLAYLIST_B64 = "aHR0cHM6Ly93d3cueW91dHViZS5jb20vd2F0Y2g/dj1kNkJ6Q0VrR2QzSSZsaXN0PVJEZDZCekNFa0dkM0k="

def _preparer_journal():
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 1_000_000:
            os.remove(LOG_FILE)
    except Exception:
        pass


def _hook_thread(args):
    log("ERREUR dans un thread :", "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))


threading.excepthook = _hook_thread

# ----------------------------------------------------------------------------
# OUTILS FICHIERS
# ----------------------------------------------------------------------------


def ecrire_atomique(chemin, contenu):
    dossier = os.path.dirname(chemin)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    tmp = chemin + "." + uuid.uuid4().hex + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(contenu))
    os.replace(tmp, chemin)


def lire_fichier(chemin):
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeError):
        return ""


def _suppr(chemin):
    try:
        if chemin and os.path.exists(chemin):
            os.remove(chemin)
    except Exception:
        pass


def _maj_etat_ia(etat):
    try:
        ecrire_atomique(ETAT_FILE, etat)
    except Exception:
        pass


def _audio_avatar(identifiant):
    return os.path.join(DOSSIER_AVATAR, "audio_" + identifiant + ".mp3")


def _avatar_dispo():
    """L'avatar ecrit 'actif|heure' environ chaque seconde. Absent, en pause ou plante => False."""
    try:
        etat, t = lire_fichier(AVATAR_ETAT).split("|", 1)
        return etat == "actif" and (time.time() - float(t)) < 5.0
    except (ValueError, TypeError):
        return False


# ----------------------------------------------------------------------------
# ETAT DE LA VOIX
# ----------------------------------------------------------------------------
file_voix = queue.Queue()       # (epoque, texte) a dire
file_lecture = queue.Queue()    # (epoque, id, mp3, avatar_ok) pret a etre lu
voix_prete = threading.Event()  # la synthese vocale (edge_tts) est chargee
mixer_pret = threading.Event()  # le haut-parleur est initialise

_verrou = threading.Lock()
_epoque = 0          # augmente a chaque "stop" : les phrases de l'ancienne epoque sont jetees
_restant = 0         # nombre de phrases demandees et pas encore terminees
en_parole = False    # vrai tant qu'il reste des phrases a dire (le micro est alors ignore)
ecoute_libre_jusqua = 0.0
DUREE_CONVERSATION = 15.0   # secondes d'inactivite avant retour a l'ecoute stricte


def _phrase_finie(ep):
    global _restant, en_parole, ecoute_libre_jusqua
    with _verrou:
        if ep != _epoque:
            return
        _restant = max(0, _restant - 1)
        fini = _restant == 0
        if fini:
            en_parole = False
    if fini:
        ecoute_libre_jusqua = time.time() + DUREE_CONVERSATION   # on peut repondre sans dire "Jarvis"
        _maj_etat_ia("repos")


def _decouper(phrase, maxi=150, premier=60):
    """Coupe une phrase longue en morceaux : de preference aux virgules, jamais au milieu d'un groupe de mots
    quand on peut l'eviter. Le premier morceau est court pour que la voix demarre vite."""
    phrase = phrase.strip()
    limite = premier
    if len(phrase) <= limite:
        return [phrase]
    # 1) groupes naturels : apres virgule, point-virgule, deux-points
    brut = [g for g in re.split(r"(?<=[,;:])\s+", phrase) if g]
    groupes = []
    for g in brut:   # un tout petit groupe ("Un jour,") est colle au suivant
        if groupes and len(groupes[-1]) < 20:
            groupes[-1] = groupes[-1] + " " + g
        else:
            groupes.append(g)
    morceaux, courant = [], ""
    for g in groupes:
        while len(g) > limite:   # groupe trop long : on le coupe avant un mot de liaison, sinon au mot
            coupe = -1
            for m in re.finditer(r"\s(?=(?:et|mais|puis|donc|car|que|qui|où|ou|quand|pour|avec|dans|sur)\s)", g[:limite]):
                coupe = m.start()
            if coupe < limite * 0.4:
                coupe = g.rfind(" ", 0, limite)
            petits = ("de", "la", "le", "les", "un", "une", "des", "du", "au", "aux", "à", "d'", "l'", "en", "sa", "son", "ses", "ce", "cette", "mon", "ma", "mes")
            while coupe > limite * 0.4:   # on ne finit pas un morceau sur un petit mot ("de la")
                dernier = g[:coupe].split(" ")[-1].lower()
                if dernier in petits or dernier.endswith("'"):
                    coupe = g.rfind(" ", 0, coupe)
                else:
                    break
            if coupe <= 0:
                coupe = limite
            if courant:
                morceaux.append(courant)
                courant = ""
                limite = maxi
            morceaux.append(g[:coupe].strip())
            limite = maxi
            g = g[coupe:].strip()
        if courant and len(courant) + 1 + len(g) > limite:
            morceaux.append(courant)
            courant = g
            limite = maxi
        else:
            courant = (courant + " " + g).strip()
    if courant:
        morceaux.append(courant)
    return [m for m in morceaux if m]


_refus_visage = {"jusqua": 0.0}


def _traiter_micro(txt, audio=None):
    """Ordre dit au MICRO du PC. Si la reconnaissance du visage est active, seul Virus peut commander ; les autres n'ont droit
    qu'aux renseignements basiques. Les ordres du telephone et du HP n'y passent pas. Au moindre souci, l'ordre passe normalement."""
    try:
        import visage
        _c = visage.collecte(audio, txt, log)        # enregistrement de la voix en cours : on garde le son, on n'execute rien
        if _c is not None:
            if _c != visage.SILENCE:
                parler(_c)
            return
    except Exception as _ec:
        log("Voix : ignore :", _ec)
    try:
        clean = str(txt).strip(" ,.!?;:").lower().replace("\u2019", "'")
        adresse = bool(re.search(MOTS_REVEIL, clean, flags=re.I))
        libre = (not adresse) and time.time() <= ecoute_libre_jusqua and len(clean) >= 8 and len(re.findall(r"\w{2,}", clean)) >= 2
        if (adresse or libre) and not en_parole and _a_confirmer["action"] is None and not _attente_choix["options"]:
            if time.time() < _refus_visage["jusqua"]:
                return          # juste apres un refus : on ignore l'echo de la voix de Jarvis
            import visage
            phrase = visage.decider(txt, log, audio=audio, dormant=bool(_silence.get("actif")), dire=parler)
            if phrase:
                _refus_visage["jusqua"] = time.time() + 8.0
                if phrase != visage.SILENCE:
                    parler(phrase)
                return
    except Exception as _ev:
        log("Visage : ignore :", _ev)
    traiter_commande(txt)


_silence = {"actif": False, "sommeil": False}
JOURNAL_PAROLES = True   # ecrit dans le journal ce que Jarvis dit (temporaire, a couper quand ce n'est plus utile)


def parler(texte, debut=True, force=False):
    """debut=True : premier morceau court pour que la voix demarre vite."""
    global _restant, en_parole
    texte = str(texte)
    if _silence["actif"] and not force:
        log("Silence : pas dit :", texte[:80])
        return
    if NOM_IA != "Jarvis":
        texte = texte.replace("code Jarvis", "code_jarvis_").replace("Jarvis", NOM_IA).replace("code_jarvis_", "code Jarvis")   # le dossier garde son nom
    if NOM_USER != "Virus":
        texte = texte.replace("Virus", NOM_USER)
    if JOURNAL_PAROLES:
        try:
            log("Dit :", str(texte).strip()[:300])   # temporaire : pour voir ce que Jarvis repond (mettre JOURNAL_PAROLES = False pour couper)
        except Exception:
            pass
    phrases = []
    for p in re.split(r"(?<=[.!?])\s+", str(texte).strip()):
        if p.strip() and re.search(r"\w", p):   # un morceau sans lettre (« ». ») ne peut pas etre prononce
            phrases.extend(_decouper(p.strip(), premier=60 if debut else 150))
            debut = False
    if not phrases:
        return
    with _verrou:
        ep = _epoque
        _restant += len(phrases)
        en_parole = True
    for p in phrases:
        file_voix.put((ep, p))


def arreter_voix():
    global _epoque, _restant, en_parole
    with _verrou:
        _epoque += 1
        _restant = 0
        en_parole = False
    while True:
        try:
            file_voix.get_nowait()
        except queue.Empty:
            break
    while True:
        try:
            _, ident, f_mp3, _ = file_lecture.get_nowait()
            _suppr(f_mp3)
            _suppr(_audio_avatar(ident))
        except queue.Empty:
            break
    try:
        pygame.mixer.music.stop()
    except Exception:
        pass
    try:
        ecrire_atomique(LECTURE_FILE, "")
    except Exception:
        pass
    _maj_etat_ia("repos")


# ----------------------------------------------------------------------------
# THREAD 1 : PREPARATEUR  (texte -> mp3 -> demande a l'avatar)
# ----------------------------------------------------------------------------
_avatar_ignore_jusqua = 0.0


def _envoyer_a_avatar(ident, f_mp3, ep):
    """Donne le son a l'avatar et attend que ses images soient pretes. Retourne True si pret."""
    global _avatar_ignore_jusqua
    if not AVATAR_ANIME or time.time() < _avatar_ignore_jusqua:
        return False
    if not _avatar_dispo():
        log("Avatar indisponible (etat :", lire_fichier(AVATAR_ETAT), ") : voix seule")
        return False
    try:
        audio = _audio_avatar(ident)
        tmp = audio + ".tmp"
        shutil.copy2(f_mp3, tmp)
        os.replace(tmp, audio)
        ecrire_atomique(REQUETE_ID, ident)
    except Exception as e:
        log("Avatar : envoi impossible :", e)
        return False
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < ATTENTE_AVATAR_MAX:
        if lire_fichier(PRET_ID) == ident:
            return True
        if ep != _epoque:
            return False
        time.sleep(0.02)
    _avatar_ignore_jusqua = time.time() + PAUSE_SI_AVATAR_LENT
    log("Avatar trop lent (plus de %.1f s) : voix seule pendant %d s" % (ATTENTE_AVATAR_MAX, PAUSE_SI_AVATAR_LENT))
    return False



def _wav_sans_silence_fin(f_mp3):
    """Enleve le silence de fin du mp3 (source des micro-coupures entre morceaux).
    Cree f_mp3 + '.wav' ; si impossible, on jouera le mp3 tel quel."""
    try:
        import soundfile as sf
        import numpy as np
        data, sr = sf.read(f_mp3, dtype="float32", always_2d=True)
        mono = np.abs(data).max(axis=1)
        idx = np.where(mono > 0.015)[0]
        if len(idx) == 0:
            return
        fin = min(len(mono), int(idx[-1]) + int(sr * 0.06))
        sf.write(f_mp3 + ".wav", data[:fin], sr, subtype="PCM_16")
    except Exception:
        pass

def _preparateur():
    try:
        import edge_tts
    except Exception:
        log("ERREUR : module edge_tts introuvable pour CE Python. Faire : pip install edge-tts\n", traceback.format_exc())
        return
    boucle = asyncio.new_event_loop()
    voix_prete.set()
    log("Voix : synthese prete")
    while True:
        ep, texte = file_voix.get()
        if ep != _epoque:
            continue
        ident = uuid.uuid4().hex
        f_mp3 = os.path.join(tempfile.gettempdir(), "jarvis_" + ident + ".mp3")
        try:
            ok = False
            for essai in (1, 2):
                try:
                    boucle.run_until_complete(edge_tts.Communicate(_prononciation(texte), VOIX, rate=VOIX_RATE, pitch=VOIX_PITCH).save(f_mp3))
                    ok = os.path.exists(f_mp3) and os.path.getsize(f_mp3) > 0
                    if ok:
                        break
                except Exception as e:
                    log("edge_tts essai", essai, "a echoue :", e)
                    time.sleep(0.3)
            if not ok:
                log("Voix : synthese impossible (internet ?) pour :", texte)
                _suppr(f_mp3)
                _phrase_finie(ep)
                continue
            if ep != _epoque:
                _suppr(f_mp3)
                continue
            avatar_ok = _envoyer_a_avatar(ident, f_mp3, ep)
            _wav_sans_silence_fin(f_mp3)
            if ep != _epoque:
                _suppr(f_mp3)
                _suppr(_audio_avatar(ident))
                continue
            file_lecture.put((ep, ident, f_mp3, avatar_ok))
        except Exception:
            log("Erreur preparation voix :", traceback.format_exc())
            _suppr(f_mp3)
            _phrase_finie(ep)


# ----------------------------------------------------------------------------
# THREAD 2 : LECTEUR  (joue le mp3 et donne le top depart a l'avatar)
# ----------------------------------------------------------------------------
def _init_mixer():
    for essai in (1, 2, 3):
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
            return True
        except Exception as e:
            log("pygame.mixer.init a echoue (essai", essai, ") :", e)
            time.sleep(1)
    return False


def _lecteur():
    if _init_mixer():
        mixer_pret.set()
        log("Voix : haut-parleur pret")
    while True:
        ep, ident, f_mp3, avatar_ok = file_lecture.get()
        if ep != _epoque:
            _suppr(f_mp3)
            _suppr(_audio_avatar(ident))
            continue
        try:
            if not pygame.mixer.get_init() and not _init_mixer():
                log("Voix : pas de haut-parleur, phrase ignoree")
                continue
            mixer_pret.set()
            _maj_etat_ia("parle")
            pygame.mixer.music.load(f_mp3 + ".wav" if os.path.exists(f_mp3 + ".wav") else f_mp3)
            pygame.mixer.music.play()
            t_lecture = time.perf_counter()
            # le son demarre ici : c'est l'instant de reference pour les levres
            debut_ns = time.perf_counter_ns() + int(DECALAGE_LECTURE_MS * 1_000_000)
            if avatar_ok:
                try:
                    ecrire_atomique(LECTURE_FILE, ident + "|" + str(debut_ns))
                except Exception:
                    pass
            while pygame.mixer.music.get_busy() and ep == _epoque:
                time.sleep(0.02)
            if ep != _epoque:
                pygame.mixer.music.stop()
            log("Lecture terminee : %.2f s (avatar %s)" % (time.perf_counter() - t_lecture, "anime" if avatar_ok else "non"))
            try:
                pygame.mixer.music.unload()
            except Exception:
                pass
        except Exception:
            log("Erreur lecture voix :", traceback.format_exc())
        finally:
            try:
                if lire_fichier(LECTURE_FILE).startswith(ident):
                    ecrire_atomique(LECTURE_FILE, "")
            except Exception:
                pass
            _suppr(f_mp3)
            _suppr(f_mp3 + ".wav")
            _suppr(_audio_avatar(ident))
            _phrase_finie(ep)


LM_IDS = []                 # modeles vus dans LM Studio
LM_MODEL_BASE = [None]      # le modele "normal" (celui des reglages)
_mode_leger = False         # True quand Unity est ouvert : on passe sur des versions plus legeres
_stt_leger = {"obj": None, "essaye": False}


def _modele_leger():
    """Un petit modele pour quand Unity est ouvert (discussion sur processeur). None s'il n'y en a pas dans LM Studio."""
    for cle in ("qwen3.5-2b", "qwen3.5-1.5b", "qwen3-1.7b", "qwen2.5-3b", "qwen2.5-1.5b", "qwen3.5-4b"):
        for i in LM_IDS:
            if cle in i.lower() and "coder" not in i.lower():
                return i
    return None


def _stt_leger_obtenir():
    """Reconnaissance vocale plus legere ('base'), chargee une seule fois. None si indisponible (on garde alors 'small')."""
    if _stt_leger["obj"] is None and not _stt_leger["essaye"]:
        _stt_leger["essaye"] = True
        try:
            _stt_leger["obj"] = WhisperModel("base", device="cpu", compute_type="int8")
            log("Reconnaissance vocale legere (base) prete")
        except Exception as e:
            log("Reconnaissance vocale legere indisponible, je garde la normale :", e)
    return _stt_leger["obj"]


def choisir_modele_lm():
    """Demande a LM Studio la liste des modeles et verifie que LM_MODEL existe (sinon cherche un nom proche)."""
    global LM_MODEL
    try:
        r = requests.get(LM_URL.replace("/chat/completions", "/models"), proxies={"http": None, "https": None}, timeout=4)
        ids = [m["id"] for m in r.json().get("data", [])]
        log("LM Studio : modeles disponibles :", ", ".join(ids) if ids else "(aucun)")
        LM_IDS[:] = ids
        if LM_MODEL in ids:
            pass
        else:
            proches = [i for i in ids if LM_MODEL.lower() in i.lower()]
            if proches:
                LM_MODEL = proches[0]
            elif LM_MODEL_SECOURS in ids:
                log("Modele", LM_MODEL, "introuvable : utilisation de", LM_MODEL_SECOURS)
                LM_MODEL = LM_MODEL_SECOURS
        log("LM Studio : modele utilise :", LM_MODEL)
        LM_MODEL_BASE[0] = LM_MODEL
    except Exception as e:
        log("LM Studio injoignable pour l'instant :", e)


# ----------------------------------------------------------------------------
# COMMANDES
# ----------------------------------------------------------------------------
def _touche(code):
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    time.sleep(0.02)
    ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def regler_son(dem):
    m = re.search(r"(\d+)", dem)
    crans = max(1, round((int(m.group(1)) if m else 10) / 2))
    if any(x in dem for x in ("coupe", "muet")):
        _touche(0xAD)
        return "Son coupé, Virus."
    if any(x in dem for x in ("baisse", "diminue", "moins fort")):
        for _ in range(crans):
            _touche(0xAE)
        return "Volume baissé, Virus."
    if any(x in dem for x in ("monte", "augmente", "plus fort")):
        for _ in range(crans):
            _touche(0xAF)
        return "Volume augmenté, Virus."
    return "C'est fait, Virus."


if NOM_IA.lower() == "jarvis":
    # "avis", "service", "devis", "j'arrive" sont de vrais mots : ils ne reveillent Jarvis qu'en TOUT DEBUT de phrase
    # (sinon "a mon avis..." ou "le service client..." lance une reponse sans que personne n'ait dit Jarvis)
    MOTS_REVEIL = r"(?:\b(?:jarvis|j'arvis|jarvice|jarvi|jarvisse|jarvise|jarves|jarbis|jarbi|garvis|djarvis|charvis|gervais|jarvès|jervis|jervice|jervise|gervis|djervis|chervis|jarvice|jarvys|jarviss)\b|^\W*(?:j'arrive|service|avis|devis)\b)"
else:       # nom choisi + les ecritures que la reconnaissance vocale donne parfois (ajoutees dans variantes_nom)
    MOTS_REVEIL = r"\b(?:" + "|".join(re.escape(m.lower()) for m in [NOM_IA] + _REGLAGES["variantes_nom"]) + r")\b"

# ----------------------------------------------------------------------------
# ACTIONS SUR LE PC (reprises de l'ancien Jarvis : scripts du meme dossier)
# ----------------------------------------------------------------------------
DOSSIER_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
_verrou_actions = threading.Lock()   # une seule action sur le PC a la fois (souris / clavier)
_modules = {}


def _module(nom):
    """Charge un script d'actions seulement quand on en a besoin. S'il manque, on le dit dans le journal."""
    if nom in _modules:
        return _modules[nom]
    try:
        if DOSSIER_SCRIPTS not in sys.path:
            sys.path.insert(0, DOSSIER_SCRIPTS)
        os.environ["JARVIS_LM_MODEL"] = LM_MODEL   # les anciens scripts utilisent le modele leger
        m = __import__(nom)
        if nom == "agent_bureau":
            m.MODEL = LM_MODEL          # utiliser le modele leger charge, pas l'ancien 9B
        _modules[nom] = m
    except Exception:
        log("Module d'actions indisponible :", nom, "\n", traceback.format_exc())
        _modules[nom] = None
    return _modules[nom]


_attente_oui_non = {"actif": False}
# Toutes les facons de dire oui / non (la reconnaissance vocale ecrit "ouais", "ouai", "wouais", "yes"...)
_MOTS_OUI = r"(?:oui|oui oui|ouais|ouai|ouaip|ouep|ouè|oué|ouaï|ouaïs|ouaiss|wouais|wouai|waï|wai|wé|yes|yep|yeah|yup|ok|okay|okey|d'accord|d accord|dac|d'acc|bien sûr|bien sur|carrément|carrement|exactement|affirmatif|volontiers|absolument|évidemment|evidemment|avec plaisir|allez|go)"
_MOTS_NON = r"(?:non|non non|nan|nope|no|pas du tout|jamais|negatif|négatif|surtout pas)"


def _progression(texte="Toujours en cours, Virus.", delai=15):
    """Tant qu'une action n'est pas finie, Jarvis dit regulierement qu'elle est toujours en cours."""
    stop = threading.Event()

    def boucle():
        while not stop.wait(delai):
            if not _attente_oui_non["actif"]:      # pas de "toujours en cours" pendant qu'on attend le oui/non de Virus
                parler(texte)
    threading.Thread(target=boucle, name="progression", daemon=True).start()
    return stop


def _action(nom_module, fonction, *args):
    m = _module(nom_module)
    if m is None or not hasattr(m, fonction):
        parler("Cette action n'est pas disponible, Virus.")
        return False
    stop = _progression()
    try:
        with _verrou_actions:
            getattr(m, fonction)(*args)
        return True
    except Exception:
        log("Erreur action", nom_module + "." + fonction, ":", traceback.format_exc())
        parler("Je n'ai pas réussi cette action, Virus.")
        return False
    finally:
        stop.set()


def _touche_media(code):
    ctypes.windll.user32.keybd_event(code, 0, 1, 0)
    time.sleep(0.05)
    ctypes.windll.user32.keybd_event(code, 0, 3, 0)



_APPS_FERMABLES = (
    (("firefox", "fire fox", "firefoxe"), "firefox.exe", "Firefox"),
    (("chrome", "crome", "crôme", "google"), "chrome.exe", "Chrome"),
    (("edge",), "msedge.exe", "Edge"),
    (("spotify",), "Spotify.exe", "Spotify"),
    (("discord",), "Discord.exe", "Discord"),
    (("vlc",), "vlc.exe", "VLC"),
)


def _processus_present(exe):
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + exe, "/NH"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=0x08000000)
        return exe.lower() in (r.stdout or "").lower()
    except Exception:
        return False


def _fermer_application(exe):
    """Ferme une application et VERIFIE qu'elle est bien fermee. Renvoie 'fermee', 'absente' ou 'echec'."""
    if not _processus_present(exe):
        return "absente"
    for force in (False, True):
        try:
            subprocess.run(["taskkill", "/IM", exe, "/T"] + (["/F"] if force else []), capture_output=True,
                           creationflags=0x08000000, timeout=15)
        except Exception:
            pass
        for _ in range(8):
            time.sleep(0.5)
            if not _processus_present(exe):
                return "fermee"
    return "echec"


def _app_de_la_musique():
    """Application (Firefox/Chrome...) qui joue la musique en ce moment, d'apres le lecteur multimedia."""
    async def _go():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
        mgr = await MM.request_async()
        for se in list(mgr.get_sessions()):
            ident = (se.source_app_user_model_id or "").lower()
            for mots, exe, nom in _APPS_FERMABLES:
                if any(m in ident for m in mots) or exe.lower().replace(".exe", "") in ident:
                    return exe, nom
        return None
    try:
        return asyncio.run(_go())
    except Exception:
        return None


def _etats_lecteurs():
    """Liste des etats des lecteurs de musique/video ouverts (4 = en lecture, 5 = en pause). [] = aucun lecteur."""
    async def _go():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
        mgr = await MM.request_async()
        etats = []
        for se in list(mgr.get_sessions()):
            try:
                etats.append(int(se.get_playback_info().playback_status))
            except Exception:
                pass
        return etats
    try:
        return asyncio.run(_go())
    except Exception:
        return None     # illisible : on ne peut rien affirmer


def _titre_media_et_precedent():
    """Essaie 'piste precedente' ; renvoie (titre_avant, titre_apres). Titres vides si illisibles."""
    async def _go():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
        mgr = await MM.request_async()
        cible = None
        for se in list(mgr.get_sessions()):
            ident = (se.source_app_user_model_id or "").lower()
            if any(n in ident for n in ("chrome", "msedge", "firefox", "spotify", "vlc")):
                cible = se
                break
        if cible is None:
            cible = mgr.get_current_session()
        if cible is None:
            return "", ""
        av = (await cible.try_get_media_properties_async()).title or ""
        await cible.try_skip_previous_async()
        await asyncio.sleep(1.6)
        ap = (await cible.try_get_media_properties_async()).title or ""
        return av, ap
    return asyncio.run(_go())


def _chrome_retour_arriere():
    """Met la fenetre Chrome YouTube au premier plan et fait Alt+Gauche (page precedente)."""
    u = ctypes.windll.user32
    trouve = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                if "YouTube" in buf.value and ("Chrome" in buf.value or "Firefox" in buf.value):
                    trouve.append(hwnd)
        return True
    u.EnumWindows(proto(cb), 0)
    if not trouve:
        return False
    u.keybd_event(0x12, 0, 0, 0)  # Alt (astuce pour avoir le droit de passer au premier plan)
    u.keybd_event(0x12, 0, 2, 0)
    u.ShowWindow(trouve[0], 9)
    u.SetForegroundWindow(trouve[0])
    time.sleep(0.4)
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x25, 0, 0, 0)
    u.keybd_event(0x25, 0, 2, 0)
    u.keybd_event(0x12, 0, 2, 0)
    return True


def _infos_media():
    """(titre, artiste) du morceau en cours dans le lecteur ; ('', '') si rien ou illisible."""
    async def _go():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
        mgr = await MM.request_async()
        cible = None
        for se in list(mgr.get_sessions()):
            ident = (se.source_app_user_model_id or "").lower()
            if any(n in ident for n in ("chrome", "msedge", "firefox", "spotify", "vlc")):
                cible = se
                break
        if cible is None:
            cible = mgr.get_current_session()
        if cible is None:
            return "", ""
        p = await cible.try_get_media_properties_async()
        return (p.title or ""), (p.artist or "")
    try:
        return asyncio.run(_go())
    except Exception:
        return "", ""


def _phrase_morceau():
    """Phrase parlee : titre + chanteur (le chanteur est le nom donne par le lecteur : sur YouTube, souvent la chaine)."""
    titre, artiste = _infos_media()
    artiste = re.sub(r"\s*-\s*Topic$", "", artiste.strip(), flags=re.I)
    if not titre:
        return ""
    if artiste and artiste.lower() not in titre.lower():
        return "%s, de %s." % (titre, artiste)
    return titre + "."


def _titre_media():
    """Titre du morceau en cours (lecteur du navigateur). Vide si illisible."""
    async def _go():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
        mgr = await MM.request_async()
        cible = None
        for se in list(mgr.get_sessions()):
            ident = (se.source_app_user_model_id or "").lower()
            if any(n in ident for n in ("chrome", "msedge", "firefox", "spotify", "vlc")):
                cible = se
                break
        if cible is None:
            cible = mgr.get_current_session()
        if cible is None:
            return ""
        return (await cible.try_get_media_properties_async()).title or ""
    try:
        return asyncio.run(_go())
    except Exception:
        return ""


def _youtube_suivante_clavier():
    """Met la fenetre YouTube au premier plan et appuie sur Maj+N (video suivante de YouTube)."""
    u = ctypes.windll.user32
    fen = _fenetres_youtube()
    if not fen:
        return False
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    u.ShowWindow(fen[0], 9)
    u.SetForegroundWindow(fen[0])
    time.sleep(0.5)
    u.keybd_event(0x10, 0, 0, 0)
    u.keybd_event(0x4E, 0, 0, 0)
    u.keybd_event(0x4E, 0, 2, 0)
    u.keybd_event(0x10, 0, 2, 0)
    return True


def _titre_fenetre_yt():
    """Titre de la fenetre YouTube (change tout de suite quand la video change). Vide si introuvable."""
    try:
        u = ctypes.windll.user32
        fen = _fenetres_youtube()
        if not fen:
            return ""
        n = u.GetWindowTextLengthW(fen[0])
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(fen[0], buf, n + 1)
        return buf.value
    except Exception:
        return ""


def _a_change(av_media, av_fen, delai=4.0):
    """Attend (jusqu'a 'delai' s) que le titre du lecteur ou celui de la fenetre change. True si la piste a change."""
    fin = time.time() + delai
    while time.time() < fin:
        time.sleep(0.4)
        nm, nf = _titre_media(), _titre_fenetre_yt()
        if (nm and av_media and nm != av_media) or (nf and av_fen and nf != av_fen):
            return True
    return False


def _piste_suivante():
    """Piste suivante, VERIFIEE : on ne dit 'suivante' que si le titre a vraiment change."""
    try:
        with _verrou_actions:
            av, avf = _titre_media(), _titre_fenetre_yt()
            m = _module("media_control")
            if m is not None and hasattr(m, "changer_piste"):
                m.changer_piste("next")
            if _a_change(av, avf, 3.5):
                log("Suivant : la piste a change (touche multimedia)")
                time.sleep(0.8)
                return True
            if not av and not avf:
                return True     # titres illisibles : on ne peut pas verifier
            ok = _youtube_suivante_clavier()
            log("Suivant : raccourci YouTube Maj+N :", ok)
            if ok and _a_change(av, avf, 3.5):
                log("Suivant : la piste a change (Maj+N)")
                time.sleep(0.8)
                return True
            log("Suivant : le titre n'a pas change :", (av or avf)[:50])
            return False
    except Exception:
        log("Erreur suivant :", traceback.format_exc())
        return False


def _piste_precedente():
    """Piste precedente ; si le titre ne change pas (ex. une seule video YouTube), retour a la page precedente."""
    try:
        with _verrou_actions:
            av, ap = _titre_media_et_precedent()
        log("Precedent : titre avant =", av[:40], "| apres =", ap[:40])
        if av and av != ap:
            return True
        ok = _chrome_retour_arriere()
        log("Precedent : retour en arriere dans Chrome :", ok)
        return ok
    except Exception:
        log("Erreur precedent :", traceback.format_exc())
        return False



def _fenetres_youtube():
    u = ctypes.windll.user32
    res = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                if "YouTube" in buf.value and ("Chrome" in buf.value or "Firefox" in buf.value):
                    res.append(hwnd)
        return True
    u.EnumWindows(proto(cb), 0)
    return res


def _toutes_fenetres_chrome():
    """Fenetres de navigateur (Chrome ou Firefox)."""
    u = ctypes.windll.user32
    res = {}
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            c = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(hwnd, c, 64)
            if c.value in ("Chrome_WidgetWin_1", "MozillaWindowClass"):
                n = u.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                res[hwnd] = buf.value
        return True
    u.EnumWindows(proto(cb), 0)
    return res


def _ramener_fenetre_musique():
    """Ramene a l'ecran la fenetre du navigateur de la musique (placee hors ecran)."""
    u = ctypes.windll.user32
    class _R(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    n = 0
    for h in list(_toutes_fenetres_chrome().keys()):
        r = _R()
        u.GetWindowRect(h, ctypes.byref(r))
        if r.l <= -20000 or r.t <= -20000 or u.IsIconic(h):
            u.ShowWindow(h, 9)
            u.SetWindowPos(h, 0, 120, 80, 1100, 700, 0x0044)
            u.SetForegroundWindow(h)
            n += 1
    log("Fenetre musique ramenee :", n)
    return n


def _vider_corbeille_avec_accord():
    """'vide la corbeille' : Jarvis annonce le nombre d'elements, demande oui, puis vide (definitif)."""
    try:
        class _Q(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong), ("taille", ctypes.c_longlong), ("nombre", ctypes.c_longlong)]
        q = _Q()
        q.cbSize = ctypes.sizeof(_Q)
        ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(q))
        n, mo = int(q.nombre), int(q.taille) // (1024 * 1024)
    except Exception:
        n, mo = -1, 0
    if n == 0:
        parler("La corbeille est déjà vide, %s." % NOM_USER)
        return
    detail = ("Elle contient %d élément%s, environ %d méga-octets. " % (n, "s" if n > 1 else "", mo)) if n > 0 else ""
    if not _demander_oui_non("%sTu confirmes que je vide la corbeille ? Ce sera définitif, tu ne pourras plus rien récupérer. Dis oui ou non." % detail):
        parler("D'accord, je ne touche à rien, %s." % NOM_USER)
        return
    try:
        r = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)
        log("Corbeille videe sur ordre :", r, "(%d elements)" % n)
        parler("C'est fait, la corbeille est vidée, %s." % NOM_USER if r in (0, 1) else "Je n'ai pas réussi à vider la corbeille, %s." % NOM_USER)
    except Exception:
        log("Corbeille : echec", traceback.format_exc())
        parler("Je n'ai pas réussi à vider la corbeille, %s." % NOM_USER)


def _chemin_chrome():
    for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                 os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "")):
        c = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
        if os.path.exists(c):
            return c
    return None


def _lancer_lecture_si_besoin():
    """Si aucun lecteur ne joue apres quelques secondes, envoie la touche Lecture (une seule fois)."""
    async def _un_lecteur_joue():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
        mgr = await MM.request_async()
        etats = []
        for se in list(mgr.get_sessions()):
            try:
                etats.append(int(se.get_playback_info().playback_status))
            except Exception:
                pass
        return (4 in etats), etats      # 4 = en lecture
    try:
        etats = []
        for _ in range(10):
            time.sleep(1.0)
            joue, etats = asyncio.run(_un_lecteur_joue())
            if joue:
                log("Playlist : la musique joue deja (rien a faire)")
                return
        _touche_media(0xB3)
        log("Playlist : rien ne jouait apres 10 s, touche Lecture envoyee (etats =", etats, ")")
    except Exception:
        log("Erreur lecture auto :", traceback.format_exc())


def _chemin_firefox():
    for base in (os.environ.get("PROGRAMFILES", r"C:\\Program Files"),
                 os.environ.get("PROGRAMFILES(X86)", r"C:\\Program Files (x86)")):
        c = os.path.join(base, "Mozilla Firefox", "firefox.exe")
        if os.path.exists(c):
            return c
    return None


def _lancer_playlist_discret():
    """Ouvre la playlist dans une NOUVELLE fenetre Chrome et reduit seulement celle-la."""
    avant = set(_toutes_fenetres_chrome().keys())
    pref = (_REGLAGES.get("navigateur") or "").lower()          # "chrome", "firefox" ou vide (automatique)
    firefox = _chemin_firefox() if pref != "chrome" else None
    chrome = _chemin_chrome() if pref != "firefox" else None
    marqueur = os.path.join(os.path.dirname(LOG_FILE), "musique_deja_ouverte.txt")
    if not os.path.exists(marqueur):
        # toute premiere fois : fenetre bien visible, pour pouvoir accepter la page des cookies de YouTube
        try:
            with open(marqueur, "w") as f:
                f.write("ok")
        except Exception:
            pass
        navig = firefox or chrome
        if navig:
            subprocess.Popen([navig, "-new-window", _url_playlist()] if navig == firefox else [navig, "--new-window", _url_playlist()])
        else:
            os.startfile(_url_playlist())
        log("Playlist : premiere ouverture, fenetre visible (accepte la page des cookies si elle s'affiche)")
        threading.Thread(target=_lancer_lecture_si_besoin, daemon=True).start()
        return
    if firefox:
        subprocess.Popen([firefox, "-new-window", _url_playlist()])
    elif not chrome:
        os.startfile(_url_playlist())
        log("Playlist lancee (Chrome introuvable : fenetre non reduite)")
        return
    else:
        subprocess.Popen([chrome, "--new-window", "--window-position=-32000,-32000", "--window-size=900,600", _url_playlist()])
    u = ctypes.windll.user32
    for _ in range(40):
        time.sleep(0.25)
        nouv = [h for h in _toutes_fenetres_chrome() if h not in avant]
        if nouv:
            time.sleep(1.0)
            for h in nouv:
                u.ShowWindow(h, 4)  # visible mais sans prendre le focus
                u.SetWindowPos(h, 0, -32000, -32000, 0, 0, 0x0015)  # hors de tous les ecrans
            log("Playlist lancee en arriere-plan (nouvelle fenetre placee hors ecran)")
            threading.Thread(target=_lancer_lecture_si_besoin, daemon=True).start()
            return
    log("Playlist lancee (nouvelle fenetre non trouvee)")
    if firefox:        # Firefox : fenetre visible, on lance juste la lecture si rien ne joue
        threading.Thread(target=_lancer_lecture_si_besoin, daemon=True).start()


_playlist_choisie = {"url": None}


def _url_playlist():
    """Lien de la playlist : celui des reglages ; sans fichier de reglages, la playlist d'origine ; sinon None (recherche)."""
    if _playlist_choisie["url"]:
        return _playlist_choisie["url"]
    m = _REGLAGES["liens"].get("musique")
    if m:
        return m
    if _REGLAGES["liens_definis"]:
        return None
    try:
        return base64.b64decode(PLAYLIST_B64).decode()
    except Exception:
        return "https://youtube.com"


def ct_ias():
    """IA en ligne ajoutees par la personne (ChatGPT...)."""
    try:
        return _module("chercheur_technique")._ias_supplementaires()
    except Exception:
        return []


def _sans_accents(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")


def _lien_demande(dem):
    """Un lien perso (streaming, ...) dont le nom est dans la phrase."""
    d = _sans_accents(dem)
    for nom, url in _REGLAGES["liens"].items():
        if nom == "musique":
            continue
        noms = {_sans_accents(nom)}
        try:        # on reconnait aussi le nom du site (netflix, disney, lozpad...)
            import urllib.parse as _up
            h = (_up.urlparse(url if "//" in url else "https://" + url).hostname or "").replace("www.", "")
            if h.count(".") >= 1:
                noms.add(h.split(".")[-2])
        except Exception:
            pass
        if nom == "streaming":
            noms.update(("film", "films", "serie", "series"))
        if any(n and n in d for n in noms):
            return nom, url
    return None, None


def _nettoyer_texte(t):
    t = re.sub(r"[*_#`«»\"“”]+", "", t)
    return t.strip()


_RE_FAUSSE_ACTION = re.compile(
    r"(\b[ée]tape\s*\d|j'en suis [àa]|je suis en train|je m'en occupe|je m'y mets|je vais (?:te |vous )?(?:cr[ée]er|installer|ouvrir|lancer|pr[ée]parer|g[ée]n[ée]rer|coder|[ée]crire|faire|t[ée]l[ée]charger)|"
    r"c'est (?:fait|pr[êe]t|termin[ée]|install[ée]|cr[ééee]+)|j'ai (?:cr[ée]{1,2}|ouvert|lanc[ée]|install[ée]|fait|envoy[ée]|supprim[ée]|termin[ée]|t[ée]l[ée]charg[ée]|g[ée]n[ée]r[ée]|[ée]crit|programm[ée])|"
    r"\b(?:dossier|fichier|document)s?\s+(?:cr[ée]{1,2}|enregistr[ée]|supprim[ée]|d[ée]plac[ée]|copi[ée]|envoy[ée])e?s?\b|"
    r"en cours de (?:cr[ée]ation|installation|t[ée]l[ée]chargement|g[ée]n[ée]ration)|un instant|patiente|voici (?:le|ton|ta|votre) (?:code|fichier|extension|lien)|"
    r"\b(?:1|2|3|4|5)\s*[.)]\s+\w)", re.I)


# phrases de presentation / de limites que Virus ne veut plus entendre ("je suis l'intelligence artificielle de Virus, je ne peux rien faire sur ton bureau...")
# Les capacités et les limites réelles peuvent être expliquées.
_RE_PRESENTATION = re.compile(r"(?!)")
_RE_LIMITES = re.compile(r"(?!)")
_RE_SAIS_PAS_FAIRE = re.compile(r"^\s*[çc]a,?\s+je ne sais pas encore (?:le )?faire", re.I)

# --- Historique conversationnel persistant JARVIS ---
_HIST_PATH = os.path.join(os.path.dirname(LOG_FILE), "historique_conversations.json")
_HIST_LOCK = threading.RLock()
_HIST_OK = True
_HIST_DATA = {"version": 1, "conversations": []}

def _historique_conversations_jarvis():
    import json
    global _HIST_OK, _HIST_DATA
    if not os.path.isfile(_HIST_PATH):
        return
    try:
        with open(_HIST_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("conversations"), list):
            raise ValueError("Format d'historique invalide")
        _HIST_DATA = data
    except Exception as e:
        _HIST_OK = False
        log("Historique : fichier illisible, aucune écriture pour préserver les données :", e)

def _historique_sauver_jarvis():
    import json
    if not _HIST_OK:
        return
    tmp = _HIST_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_HIST_DATA, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _HIST_PATH)
    except Exception as e:
        log("Historique : erreur de sauvegarde :", e)
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass

_historique_conversations_jarvis()
_HIST_ACTIVE = {
    "id": str(uuid.uuid4()),
    "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    "messages": []
}
_HIST_DATA["conversations"].append(_HIST_ACTIVE)

def _historique_ajouter_jarvis(role, content):
    with _HIST_LOCK:
        _HIST_ACTIVE["messages"].append({
            "role": role,
            "content": str(content),
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z")
        })
        _HIST_ACTIVE["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        _historique_sauver_jarvis()

def _historique_contexte_jarvis():
    with _HIST_LOCK:
        # Le dernier message est la demande actuelle : elle est déjà ajoutée séparément.
        anciens = _HIST_ACTIVE["messages"][:-1]
        return list(anciens[-40:])  # 20 échanges maximum

# --- Fin de l'historique conversationnel ---
# --- Recherche dans les anciennes conversations ---
_RE_SOUVENIR = re.compile(
    r"(retrouve(?:-moi)? (?:notre|la|cette|nos)? ?(?:discussion|conversation|[ée]change)s?|"
    r"(?:tu )?te souviens|souviens[- ]tu|tu (?:te )?rappelles?|rappelle[- ]toi|"
    r"qu'est[- ]ce (?:qu'|que )?on (?:avait|a) (?:d[ée]cid[ée]|dit|pr[ée]vu|convenu|parl[ée])|"
    r"de quoi (?:on|nous) (?:avait|avons|a) parl[ée]|on avait (?:d[ée]cid[ée]|dit|pr[ée]vu|parl[ée])|"
    r"notre (?:derni[èe]re )?(?:discussion|conversation))", re.I)
_RE_QUESTION_PERSO = re.compile(r"(quel(?:le)?s? (?:est|sont|[ée]tait|[ée]taient) (?:mon|ma|mes)\b|c'est quoi (?:mon|ma|mes)\b|comment (?:s'appelle|je m'appelle|s'appellent)|(?:tu )?(?:sais|connais) (?:mon|ma|mes)\b)", re.I)
_RE_REPONSE_VIDE = re.compile(r"je ne (?:connais|sais) pas|rien retrouv|je n'ai pas (?:de r[ée]ponse|compris)", re.I)
_MOTS_VIDES = set("le la les un une des de du d l et ou a au aux en sur sous dans pour par avec sans que qui quoi quel quelle quels quelles est es suis sont etait ete avait avais ai as on nous vous tu te ton ta tes mon ma mes notre nos votre vos ce cet cette ces se sa son ses y ne pas plus ca cela ceci moi toi lui elle il ils elles je j m t s c qu n retrouve discussion conversation echange echanges souviens souvient rappelle rappelles decide dit prevu convenu parle parlait derniere avoir etre fait faire peux peut veux veut dis dire donne raconte explique parle parler montre cherche dites donnez".split())

def _sans_accents_jarvis(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")

def _historique_recherche_jarvis(dem):
    """Retourne None si la demande n'est pas une recherche de souvenir, sinon un texte de passages retrouves (ou '')."""
    explicite = bool(_RE_SOUVENIR.search(dem))
    # Recherche automatique : pour toute demande, on regarde d'abord dans les anciennes conversations.
    mots = [m for m in re.findall(r"[a-z0-9]+", _sans_accents_jarvis(dem)) if len(m) > 2 and m not in _MOTS_VIDES]
    if not mots:
        return "" if explicite else None
    candidats = []
    with _HIST_LOCK:
        for conv in _HIST_DATA.get("conversations", []):
            msgs = conv.get("messages", [])
            for i, m in enumerate(msgs):
                if conv is _HIST_ACTIVE and i >= len(msgs) - 1:
                    continue  # la demande en cours
                brut = str(m.get("content", ""))
                if m.get("role") == "assistant" and _RE_REPONSE_VIDE.search(brut):
                    continue  # une ancienne reponse 'je ne sais pas' ne prouve rien
                if m.get("role") == "user" and (brut.strip().endswith("?") or re.match(r"\s*(?:quel|quelle|c'est quoi|comment|est-ce|tu sais|tu connais)", brut, re.I)):
                    continue  # une ancienne question n'apporte pas d'information
                texte = _sans_accents_jarvis(brut)
                note = sum(1 for w in mots if w in texte)
                if note and (explicite or note * 2 >= len(mots)):
                    candidats.append((note, conv.get("started_at", ""), i, conv))
    if not candidats:
        return "" if explicite else None
    candidats.sort(key=lambda c: (c[0], c[1]), reverse=True)
    sortie, vus = [], set()
    for note, debut, i, conv in candidats[:5]:
        if (id(conv), i) in vus:
            continue
        vus.add((id(conv), i))
        msgs = conv["messages"]
        morceau = []
        for j in range(max(0, i - 1), min(len(msgs), i + 2)):
            qui = "Virus" if msgs[j].get("role") == "user" else "Jarvis"
            morceau.append(qui + " : " + str(msgs[j].get("content", ""))[:300])
        sortie.append("[" + str(debut)[:10] + "] " + " / ".join(morceau))
    return "\n".join(sortie)

# --- Fin de la recherche dans les anciennes conversations ---

def _souvenirs_prefixe_jarvis(dem):
    # Les souvenirs sont mis DANS le message de Virus : Qwen refuse un 2e message 'system' apres l'historique.
    msgs = _souvenirs_messages_jarvis(dem)
    if not msgs:
        return ""
    return "[Notes internes, ne les cite pas telles quelles] " + msgs[0]["content"] + "\n\nDemande de Virus : "

def _souvenirs_messages_jarvis(dem):
    try:
        trouve = _historique_recherche_jarvis(dem)
    except Exception as e:
        log("Recherche d'anciennes conversations : erreur :", e)
        return []
    if trouve is None:
        return []
    if not trouve:
        return [{"role": "system", "content": "Tu as cherché dans tes anciennes conversations et tu n'as rien trouvé. Réponds exactement : Je n'ai rien retrouvé là-dessus, Virus."}]
    if _RE_SOUVENIR.search(dem):
        return [{"role": "system", "content": "Voici des passages retrouvés dans tes anciennes conversations avec Virus (le plus pertinent d'abord) :\n" + trouve + "\nRéponds à la demande de Virus en une ou deux phrases courtes, en te basant UNIQUEMENT sur ces passages, en le tutoyant. Si les passages ne répondent pas, dis : Je n'ai rien retrouvé là-dessus, Virus."}]
    return [{"role": "system", "content": "Passages retrouvés dans tes anciennes conversations avec Virus (peut-être utiles) :\n" + trouve + "\nSi ces passages répondent à la demande de Virus, utilise-les pour répondre (une phrase courte, en le tutoyant). S'ils ne concernent pas sa demande, ignore-les complètement et réponds normalement."}]

# --- Tutoiement force (filtre de securite, Virus est toujours tutoye) ---
_TU_REMPLACEMENTS = [
    (r"\bje vous [ée]coute\b", "je t'écoute"),
    (r"\bvous [êe]tes\b", "tu es"), (r"\bvous avez\b", "tu as"),
    (r"\bvous pouvez\b", "tu peux"), (r"\bvous voulez\b", "tu veux"),
    (r"\bvous souhaitez\b", "tu souhaites"), (r"\bvous allez\b", "tu vas"),
    (r"\bvous devez\b", "tu dois"), (r"\bvous savez\b", "tu sais"),
    (r"\bvous aimez\b", "tu aimes"), (r"\bvous dites\b", "tu dis"),
    (r"\bvous demandez\b", "tu demandes"), (r"\bvous cherchez\b", "tu cherches"),
    (r"\bvotre\b", "ton"), (r"\bvos\b", "tes"),
    (r"\bvous\b", "te"),
]

def _tutoyer_jarvis(texte):
    try:
        for motif, rempl in _TU_REMPLACEMENTS:
            texte = re.sub(motif, lambda m, r=rempl: (r[0].upper() + r[1:]) if m.group(0)[0].isupper() else r, texte, flags=re.I)
    except Exception:
        pass
    return texte



_RE_REFUS_LM = re.compile(r"^\s*je ne (sais pas|comprends pas la question)\b", re.I)


_RE_WEB_LM = re.compile(r"\b(m[ée]t[ée]o|temp[ée]rature|temps qu'il fait|pluie|pr[ée]visions|actualit[ée]s?|infos?|prix|score|r[ée]sultats?|cherche|recherche|internet)\b", re.I)


def _gemini_dispo():
    """Vrai si une cle Gemini est rangee sur ce PC."""
    try:
        if DOSSIER_SCRIPTS not in sys.path:
            sys.path.insert(0, DOSSIER_SCRIPTS)
        import gemini_cle
        return bool(gemini_cle.lire_cle())
    except Exception:
        return False


_RE_SAVOIR = re.compile(r"^(?:et\s+|dis[- ]moi\s+|peux[- ]tu\s+me\s+dire\s+)?(qui|quand|o[ùu]|comment|pourquoi|combien|quel(?:le)?s?|en quelle|[àa] quelle|c'est quoi|qu'est[- ]ce|que veut dire|de quoi|parle[- ]moi de|explique[- ]moi)\b", re.I)
_RE_PAS_SAVOIR = re.compile(r"\b(tu|ton|ta|tes|toi|vous|mon|ma|mes|moi|je|j'ai|[çc]a va|jarvis|l[ée]o|pc|ordinateur|windows|micro|volume|musique|heure|date|temps|m[ée]t[ée]o)\b", re.I)
_MOTS_VIDES_WIKI = set("le la les un une des de du d l est sont a ont qui que quoi quand ou où comment pourquoi combien quel quelle quels quelles et en au aux ce cet cette ces il elle on tu je me te se dis moi léo ça ca c qu s y à pas par pour dans sur avec sans entre vers est-ce qu'est peux dire explique parle ne n t m".split())


def _wikipedia(question):
    """Cherche la question sur Wikipédia (français). Retourne (titre, extrait utile) ou ("", "") si rien de sûr. Jamais d'erreur."""
    try:
        if not _RE_SAVOIR.search(question) or _RE_PAS_SAVOIR.search(question) or _RE_WEB_LM.search(question):
            return "", ""
        import urllib.request, urllib.parse, json as _js, unicodedata
        base = os.environ.get("JARVIS_WIKI_BASE", "https://fr.wikipedia.org") + "/w/api.php"

        def _get(params):
            params = dict(params, format="json", utf8=1)
            req = urllib.request.Request(base + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "Jarvis/1.0 (assistant vocal personnel)"})
            return _js.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5).read().decode("utf-8"))

        def _norm(t):
            return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")

        mots = [w for w in re.findall(r"[\w'-]+", question.lower()) if w not in _MOTS_VIDES_WIKI and len(w) > 2]
        if not mots:
            return "", ""
        j = _get({"action": "query", "list": "search", "srsearch": " ".join(mots), "srlimit": 1})
        titre = j["query"]["search"][0]["title"]
        j = _get({"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1, "titles": titre})
        texte = next(iter(j["query"]["pages"].values())).get("extract", "")
        paras = [p.strip() for p in texte.split("\n") if len(p.strip()) > 40 and not p.strip().startswith("==")]
        if not paras:
            return "", ""
        cles = set(_norm(w) for w in mots)
        _syn = (("mort", "mouri", "meur", "mourut", "decede", "tue", "assassin", "execut", "guillotin", "suicid", "deces"),
                ("ne", "nait", "naiss", "naqui"), ("invent", "decouv", "cree", "fond"), ("epous", "mari", "femme"),
                ("gagne", "victoire", "vainqu", "battu", "defait"), ("guerre", "bataille", "combat"))
        _q_norm = _norm(question)
        for groupe in _syn:
            if any(re.search(r"\b" + g + r"\w*", _q_norm) for g in groupe[:3]):
                cles.update(groupe)
        quand = bool(re.search(r"\b(quand|annee|epoque|date|en quelle)\b", _q_norm))
        notes = []
        for i, p in enumerate(paras):
            pn = _norm(p)
            sc = sum(1 for c in cles if c in pn)
            if quand and re.search(r"\b1?\d{3}\b", p):
                sc += 1
            notes.append((sc, i))
        choisis = {0}
        for sc, i in sorted(notes, key=lambda x: (-x[0], x[1]))[:3]:
            if sc > 0:
                choisis.add(i)
        sortie, total = [], 0
        for i in sorted(choisis):
            seg = paras[i][:1200]
            if total + len(seg) > 3000:
                break
            sortie.append(seg)
            total += len(seg)
        return titre, "\n".join(sortie)
    except Exception:
        return "", ""


def _repli_gemini(dem, d_abord=False, faits="", wiki=("", "")):
    """LM Studio absent : si une cle Gemini est rangee sur ce PC, Gemini repond a la place. True si une reponse a ete dite."""
    try:
        if DOSSIER_SCRIPTS not in sys.path:
            sys.path.insert(0, DOSSIER_SCRIPTS)
        import gemini_cle
        cle = gemini_cle.lire_cle()
        if not cle:
            return False
        consigne = f"Tu es {NOM_IA}, l'assistant vocal de {NOM_USER}. Tu le tutoies. Réponds en français, en une à trois phrases courtes, sans liste ni mise en forme. N'invente rien : si tu n'es pas sûr, dis-le simplement. Ne dis jamais que tu as fait une action sur le PC."
        if faits:
            consigne += f" Ce que tu sais de {NOM_USER} : {faits}"
        try:
            _ctx = ""
            try:
                _h = [x for x in _historique_contexte_jarvis()][-7:-1]
                _ctx = "".join(("- " + str(x.get("role")) + " : " + str(x.get("content"))[:300] + "\n") for x in _h)
            except Exception:
                _ctx = ""
            _q = (("Conversation récente :\n" + _ctx + "\nDernière demande : ") if _ctx else "") + dem
            if wiki and wiki[1]:
                _q += ("\n\nExtrait de Wikipédia (" + wiki[0] + ") : " + wiki[1] +
                       "\nAppuie-toi sur cet extrait s'il répond à la question. S'il ne répond pas, dis simplement que tu n'es pas sûr, sans rien inventer.")
            texte = gemini_cle.discuter(_q, consigne, cle)
        except gemini_cle.QuotaAtteint:
            if d_abord:
                return False        # plus de réponses gratuites : le modèle local prend le relais
            parler(f"Je n'ai plus de réponses gratuites pour le moment, {NOM_USER}. Réessaie plus tard.")
            return True
        log("Gemini a répondu" + (" en premier." if d_abord else " à la place de LM Studio."))
        parler(texte, debut=True)
        _historique_ajouter_jarvis("assistant", texte)
        return True
    except Exception as e:
        log("Gemini de secours : échec :", e)
        return False


_DERNIER_LONG = {"texte": ""}


def _lire_a_voix_haute(texte):
    """Dit un long texte a voix haute (sans le reecrire dans le chat)."""
    global _restant, en_parole
    texte = str(texte)
    if NOM_IA != "Jarvis":
        texte = texte.replace("code Jarvis", "code_jarvis_").replace("Jarvis", NOM_IA).replace("code_jarvis_", "code Jarvis")
    if NOM_USER != "Virus":
        texte = texte.replace("Virus", NOM_USER)
    phrases = []
    debut = True
    for p in re.split(r"(?<=[.!?])\s+", texte.strip()):
        if p.strip() and re.search(r"\w", p):
            phrases.extend(_decouper(p.strip(), premier=60 if debut else 150))
            debut = False
    if not phrases:
        return False
    with _verrou:
        ep = _epoque
        _restant += len(phrases)
        en_parole = True
    for p in phrases:
        file_voix.put((ep, p))
    return True


def _dernier_texte_long():
    """Le dernier long texte ecrit dans le chat (en memoire, sinon dans chat_sortant.jsonl)."""
    if _DERNIER_LONG.get("texte"):
        return _DERNIER_LONG["texte"]
    try:
        import json as _js
        _chat = os.path.join(os.path.dirname(DOSSIER_SCRIPTS), "chat_sortant.jsonl")
        with open(_chat, encoding="utf-8") as _f:
            lignes = _f.readlines()[-30:]
        for _l in reversed(lignes):
            try:
                t = str(_js.loads(_l).get("texte", ""))
            except Exception:
                continue
            if len(t) > 300:
                return t
    except Exception:
        pass
    return ""


def _gemini_long(dem):
    """Demande longue (resume, explique, N lignes...) : si une cle Gemini existe, Gemini repond en entier dans la fenetre de chat, la voix dit juste que c'est ecrit. True si pris en charge."""
    try:
        if DOSSIER_SCRIPTS not in sys.path:
            sys.path.insert(0, DOSSIER_SCRIPTS)
        import gemini_cle
        cle = gemini_cle.lire_cle()
        if not cle:
            return False
    except Exception:
        return False

    def _travail():
        try:
            parler(f"Je te prépare ça, {NOM_USER}.")
            consigne = (f"Tu es {NOM_IA}, l'assistant de {NOM_USER}. Tu le tutoies. Réponds en français avec un texte clair, complet et bien construit, "
                        "en respectant exactement la longueur demandée. Pas de mise en forme : pas de titres, pas d'étoiles, pas de listes à puces. Des phrases normales et des paragraphes courts.")
            texte = gemini_cle.discuter(dem, consigne, cle, max_tokens=4096, delai=90)
            log("Gemini a rédigé une réponse longue :", len(texte), "caractères")
            _DERNIER_LONG["texte"] = texte.strip()
            _chat = os.path.join(os.path.dirname(DOSSIER_SCRIPTS), "chat_sortant.jsonl")
            if os.path.isfile(_chat):
                import json as _js
                with open(_chat, "a", encoding="utf-8") as _f:
                    _f.write(_js.dumps({"t": time.time(), "texte": texte.strip()}, ensure_ascii=False) + "\n")
                parler(f"Voilà, c'est écrit dans la fenêtre du chat, {NOM_USER}. Je te le lis. Pour m'arrêter, dis : stop.")
                _lire_a_voix_haute(texte)
            else:
                parler(texte, debut=True)
            _historique_ajouter_jarvis("assistant", "(texte long écrit dans le chat)")
        except gemini_cle.QuotaAtteint:
            parler(f"Je n'ai plus de réponses gratuites pour le moment, {NOM_USER}. Réessaie plus tard.")
        except Exception as e:
            log("Gemini réponse longue : échec :", e)
            parler(f"Je n'arrive pas à joindre Gemini pour l'instant, {NOM_USER}.")

    threading.Thread(target=_travail, name="gemini-long", daemon=True).start()
    return True


_RE_LONG_GEMINI = re.compile(r"\b(r[ée]sum[ée]\w*|explique\w*|expliquer|d[ée]taill\w*|en d[ée]tail|r[ée]dige\w*|raconte\w*|dissertation)\b|\b\d+\s*(lignes?|mots|phrases|paragraphes?)\b", re.I)
_RE_PAS_LONG = re.compile(r"\b([ée]cran|fen[êe]tre|fichier|dossier|document|page|mail|vid[ée]o|youtube|musique|bureau|ordinateur|windows|programme|logiciel|application|erreur|probl[èe]me|bug|derni[èe]res?\s+minutes?)\b", re.I)


def _discussion_libre(dem):
    """Discussion libre avec LM Studio : la reponse arrive en flux et Jarvis parle des la premiere phrase."""
    if lm_changement:
        parler("Je change de mode, redis-moi ça dans quelques secondes.")
        return
    import json
    faits = ""
    m = _module("memoire_evolutive")
    if m is not None and hasattr(m, "resume_faits"):
        try:
            faits = str(m.resume_faits())
        except Exception:
            faits = ""
    if re.search(r"(?:que|qu'est[- ]ce que|quoi)\s*(?:tu\s*)?(?:peux|sais|pourrais)[- ]?(?:tu)?\s*(?:faire|m'aider)|tu\s*(?:peux|sais)\s*faire\s*quoi|(?:peux|sais)(?:[- ]?tu)* faire (?:quoi|sur (?:ce|mon) pc|ici)|tes (?:capacit|fonction|possibilit|commandes|actions)|[ée]num[èe]re(?:[- ]moi)? (?:ce que|tout ce que|tes)|liste (?:de )?(?:tes )?(?:commandes|actions|fonctions)", dem, re.I):
        _liste = [
            "Voici ce que je sais faire, Virus.",
            "La musique : la lancer, la mettre en pause, passer à la suivante ou à la précédente, et te dire quelle chanson joue.",
            "Le son : monter, baisser ou couper le volume du PC, ou d'une application.",
            "Les films et les séries : lire les titres de la page, lancer un film sur tes sites de streaming, faire défiler et scanner la page.",
            "Les programmes : ouvrir et fermer une application, ouvrir tes sites et tes liens, lancer un jeu.",
            "Les fichiers : créer ou supprimer un dossier ou un fichier sur le bureau, en retrouver un, ou chercher dans leur contenu.",
            "L'écran : regarder une fenêtre, cliquer, faire un clic droit, et régler une erreur Windows.",
            "Internet : la météo de ta ville, la date, l'heure, et des recherches.",
            "Discord : envoyer des messages, avec ta confirmation.",
            "Les minuteurs et les comptes à rebours.",
            "Les téléchargements : te prévenir quand un gros téléchargement est fini, ouvrir le dernier, ou éteindre le PC à la fin.",
            "L'état du PC : mémoire vidéo, température, diagnostic, et vérifier ou sauvegarder mes scripts.",
            "Le code : écrire du code et le faire relire par une autre IA.",
            "Et retenir ce que tu me demandes de retenir, ou simplement discuter avec toi.",
        ]
        for _i, _ph in enumerate(_liste):
            parler(_ph, debut=(_i == 0))
        return
    _deja_hist = False
    if _gemini_dispo() and not _RE_WEB_LM.search(dem):
        # une clé Gemini existe : Gemini répond en premier (bien plus fiable que le petit modèle local)
        _historique_ajouter_jarvis("user", dem)
        _deja_hist = True
        if _repli_gemini(dem, d_abord=True, faits=faits, wiki=_wikipedia(dem)):
            return
    ep = _epoque
    parle_deja = False
    ecarte = False
    # on laisse la presentation seulement si Virus la demande (qui es-tu, comment tu t'appelles...)
    _filtre_pres = not re.search(r"qui es.tu|tu es qui|pr[ée]sente|t'appelles|ton nom|c'est quoi ton", dem, re.I)
    tampon = ""
    refus_lm = ""
    if not _deja_hist:
        _historique_ajouter_jarvis("user", dem)
    _historique_reponse = []
    _historique_flux_termine = False
    _wk = _wikipedia(dem)
    _wk_txt = ("\n\nExtrait de Wikipédia (" + _wk[0] + ") — réponds seulement avec ce texte, sans rien inventer :\n" + _wk[1]) if _wk[1] else ""
    try:
        r = requests.post(LM_URL, json={
            "model": LM_MODEL,
            "reasoning_effort": "none",
            "messages": [
                {"role": "system", "content": "Tu es " + NOM_IA + ", l'assistant vocal français de " + NOM_USER + ", sur Windows 11. " + faits +
                 " Réponds par UNE seule phrase courte (moins de 15 mots), sans commentaire, sans anecdote, sans rien ajouter : si on te donne une information, réponds seulement « Noté, Virus. » ; si on te pose une question, donne seulement la réponse. Seulement si on te demande explicitement un résumé, une explication ou une histoire, réponds en 8 à 12 phrases courtes. Tutoie toujours Virus (tu, ton, ta, te), ne le vouvoie JAMAIS : n'écris jamais « vous », « votre » ni « vos ». Exemples : « Ton chiffre préféré est le treize, Virus. » et « Je ne connais pas ton chiffre préféré, Virus. » Même quand il parle de toi ou te fait une remarque, réponds par une seule phrase courte. Jamais de markdown, de balises, de liste ni d'étapes."
                 " IMPORTANT : dans cette discussion libre tu réponds seulement avec des mots. Les actions sur le PC (musique, volume, applications...) sont gérées à part par des commandes vocales : ne dis donc jamais que tu es incapable d'agir sur le PC."
                 " Si on te demande une action sur le PC que tu ne sais pas faire, réponds exactement : Ça, je ne sais pas encore le faire, Virus. N'écris jamais « je ne suis qu'un assistant » ni « je ne peux rien faire »; n'écris jamais qu'un dossier, un fichier ou un document est créé, enregistré ou envoyé. Ne te présente pas de toi-même. Si on te demande qui tu es ou ce que tu peux faire, réponds honnêtement en une phrase : un assistant vocal qui discute et qui exécute des commandes sur le PC."
                 " Ne dis jamais que tu as fait, que tu fais ou que tu vas faire une action (ouvrir, créer, installer, télécharger, étape, en cours...)."
                 " Si Virus te demande ton avis, ce que tu préfères ou ce qui est le mieux entre deux choses, donne TOUJOURS un choix net en une phrase courte avec une raison (par exemple : « Firefox, il respecte mieux ta vie privée. »), comme un ami qui tranche. Ne dis jamais « je n'ai pas d'avis », « ça dépend » ou « en tant qu'IA »."
                  " N'invente rien. Si tu n'es pas sûr de la réponse, réponds exactement : Je ne sais pas, Virus."
                 " Si la question n'est pas claire ou n'a pas de sens, réponds exactement : Je ne comprends pas la question, Virus."},
                *_historique_contexte_jarvis(),
                {"role": "user", "content": (
                    _souvenirs_prefixe_jarvis(dem) + dem + _wk_txt + (
                        "\n\nRésultats Internet en direct :\n" + _web_loc
                        if (_web_loc := (
                            _module("gemini_api")._recherche_web_ddgs(dem, log)
                            if (_module("gemini_api") and re.search(r"\b(m[?e]t[?e]o|temp[?e]rature|temps qu'il fait|pluie|pr[?e]visions|actualit[?e]s?|infos?|prix|score|r[?e]sultat|cherche|recherche|internet|qui est|c'est quoi)\b", dem, re.I))
                            else ""
                        )) else ""
                    )
                )}
            ],
            "temperature": 0.3,
            "max_tokens": 450,
            "stream": True
        }, proxies={"http": None, "https": None}, timeout=60, stream=True)
        for ligne in r.iter_lines():
            if ep != _epoque:
                break   # stop demande
            if not ligne:
                continue
            ligne = ligne.decode("utf-8", "ignore") if isinstance(ligne, bytes) else ligne
            if not ligne.startswith("data:"):
                continue
            donnees = ligne[5:].strip()
            if donnees == "[DONE]":
                _historique_flux_termine = True
                break
            try:
                morceau = json.loads(donnees)["choices"][0]["delta"].get("content") or ""
            except Exception:
                continue
            tampon += morceau
            tampon = re.sub(r"<think>.*?</think>", "", tampon, flags=re.S)
            if "<think>" in tampon:
                continue   # reflexion en cours : on attend sa fin
            while True:
                fin = re.search(r"[.!?…]+\s", tampon)
                if not fin:
                    break
                phrase, tampon = tampon[:fin.end()], tampon[fin.end():]
                phrase = _tutoyer_jarvis(_nettoyer_texte(phrase))
                if phrase and ((_filtre_pres and _RE_PRESENTATION.search(phrase)) or _RE_LIMITES.search(phrase)):
                    log("Discussion : phrase de presentation ecartee :", phrase)
                    ecarte = True
                    continue
                if phrase and not parle_deja and _RE_SAIS_PAS_FAIRE.match(phrase):
                    log("Discussion : le modele ne sait pas faire, Jarvis apprend :", phrase)
                    _apprendre_en_fond(dem)
                    parle_deja = True
                    tampon = ""
                    ep = -1
                    break
                if phrase and _RE_FAUSSE_ACTION.search(phrase):
                    log("Discussion : phrase inventee ecartee :", phrase)
                    if not parle_deja:
                        _apprendre_en_fond(dem)
                        parle_deja = True
                    tampon = ""
                    ep = -1            # on arrete la lecture de cette reponse
                    break
                if phrase and not parle_deja and _RE_REFUS_LM.match(phrase) and _gemini_dispo():
                    refus_lm, tampon, ep = phrase, "", -1     # le petit modele ne sait pas : Gemini va répondre
                    break
                if phrase:
                    parler(phrase, debut=not parle_deja)
                    _historique_reponse.append(phrase)
                    parle_deja = True
        reste = _tutoyer_jarvis(_nettoyer_texte(re.sub(r"<think>.*?(?:</think>|$)", "", tampon, flags=re.S))) if ep == _epoque else ""
        if reste and not parle_deja and not refus_lm and _RE_REFUS_LM.match(reste) and _gemini_dispo():
            refus_lm, reste = reste, ""
        if refus_lm:
            log("LM Studio ne sait pas : on demande à Gemini.")
            if not _repli_gemini(dem):
                parler(refus_lm, debut=True)
            return
        if reste and ((_filtre_pres and _RE_PRESENTATION.search(reste)) or _RE_LIMITES.search(reste)):
            log("Discussion : phrase de presentation ecartee :", reste)
            ecarte = True
            reste = ""
        if reste and not parle_deja and _RE_SAIS_PAS_FAIRE.match(reste):
            log("Discussion : le modele ne sait pas faire, Jarvis apprend :", reste)
            _apprendre_en_fond(dem)
            parle_deja = True
            reste = ""
        if reste and _RE_FAUSSE_ACTION.search(reste):
            log("Discussion : phrase inventee ecartee :", reste)
            if not parle_deja:
                _apprendre_en_fond(dem)
                parle_deja = True
            reste = ""
        if reste:
            parler(reste, debut=not parle_deja)
            _historique_reponse.append(reste)
            parle_deja = True
        if _historique_flux_termine and ep == _epoque and _historique_reponse:
            _historique_ajouter_jarvis("assistant", " ".join(_historique_reponse))
        if not parle_deja and ep == _epoque and ecarte:
            parler("Je n'ai pas compris la demande, Virus.")
        elif not parle_deja and ep == _epoque:
            log("LM Studio a repondu vide (modele :", LM_MODEL, ")")
            if not _repli_gemini(dem):
                parler("Je n'ai pas de réponse, Virus.")
    except Exception as e:
        log("Erreur LM Studio :", e)
        if not parle_deja and not _repli_gemini(dem):
            parler(f"Je n'arrive pas à joindre LM Studio, {NOM_USER}. Tu peux me donner une clé Gemini : dis « mets ma clé Gemini ».")


def _contient(dem, *mots):
    return any(x in dem for x in mots)


def _dossier_bureau():
    base = os.path.expanduser("~")
    for d in (os.path.join(base, "Desktop"), os.path.join(base, "OneDrive", "Desktop")):
        if os.path.isdir(d):
            return d
    return os.path.join(base, "Desktop")


def _creer_sur_bureau(dem):
    """'cree un dossier test sur le bureau' : creation directe et verifiee (sans passer par la souris). True si traite."""
    dem = re.sub(r"[-,;]+", " ", dem)      # Whisper ecrit "cree-moi" ou "dossier, test" : on met des espaces
    d = re.sub(r"\b(?:sur|dans|au|à|du)\s+(?:le\s+|mon\s+|ton\s+)?bureau\b", " ", dem)
    d = re.sub(r"\s+", " ", d).strip(" .!?,")
    m = re.search(r"\b(?:cr[ée]+e?r?|fais|fait|nouveau|nouvelle|ajoute|g[ée]n[èe]re)\s+(?:moi\s+)?(?:un|une|le|la)?\s*"
                  r"(dossier|r[ée]pertoire|fichier(?:\s+texte)?)\s*(?:nomm[ée]|appel[ée]|intitul[ée]|qui s'appelle|qui se nomme)?\s*(.*)$", d)
    if not m:
        return False
    genre = "dossier" if m.group(1).startswith(("dossier", "r")) else "fichier"
    nom = re.split(r"\s*[.!?]\s", m.group(2).strip() + " ")[0]          # on s'arrete a la fin de la phrase
    nom = " ".join(nom.split()[:4]).strip(" .!?,\"'«»")                  # et au plus 4 mots
    nom = re.sub(r"^(?:(?:de|du|des|le|la|un|une)\s+|(?:d'|l'))", "", nom, flags=re.I).strip()   # "dossier de test" -> "test"
    nom = re.sub(r'[\\/*?:"<>|]+', "_", nom).strip()
    if not nom:
        parler("Comment veux-tu appeler le %s, Virus ?" % genre)
        return True
    try:
        chemin = os.path.join(_dossier_bureau(), nom if genre == "dossier" or "." in nom else nom + ".txt")
        if os.path.exists(chemin):
            parler("Le %s %s existe déjà sur ton bureau, Virus." % (genre, nom))
            return True
        if genre == "dossier":
            os.makedirs(chemin)
        else:
            open(chemin, "a", encoding="utf-8").close()
        if os.path.exists(chemin):
            log("Cree sur le bureau :", chemin)
            parler("C'est fait, le %s %s est créé sur ton bureau." % (genre, nom))
        else:
            parler("Je n'ai pas réussi à créer le %s, Virus." % genre)
    except Exception:
        log("Erreur creation :", traceback.format_exc())
        parler("Je n'ai pas réussi à créer le %s, Virus." % genre)
    return True


_a_confirmer = {"expire": 0.0, "action": None, "refus": None}


def _demander_oui_non(question, delai=75):
    """Pose une question a voix haute et attend oui/non (sans mot de reveil). Renvoie True seulement pour un oui."""
    ev = threading.Event()
    rep = {"ok": False}

    def oui():
        rep["ok"] = True
        ev.set()

    def non():
        ev.set()
    _attente_oui_non["actif"] = True
    try:
        _a_confirmer["action"] = oui
        _a_confirmer["refus"] = non
        _a_confirmer["expire"] = time.time() + delai
        parler(question)
        ev.wait(delai + 2)
    finally:
        _attente_oui_non["actif"] = False
        _a_confirmer["action"] = None
        _a_confirmer["refus"] = None
    return rep["ok"]
_PROTEGES_BUREAU = ("image", "jeux", "informatique", "logiciel", "dossier perso", "dossier pro hexadrop",
                    "ia assistant personnel", "logs", "projet jeu neuroferme", "projet jeu hellisfullfrance")


def _preparer_suppression(dem):
    """'supprime le dossier test sur le bureau' : on cherche, on demande confirmation, puis CORBEILLE (jamais definitif)."""
    d = re.sub(r"\b(?:sur|dans|au|à|depuis|de|du)\s+(?:le\s+|mon\s+|ton\s+)?bureau\b", " ", dem)
    d = re.sub(r"\s+", " ", d).strip(" .!?,")
    m = re.search(r"\b(dossier|r[ée]pertoire|fichier)\s+(.+)$", d)
    if not m:
        parler("Quel dossier ou fichier du bureau dois-je supprimer, Virus ?")
        return
    nom = re.split(r"\s*[.!?]\s", m.group(2).strip() + " ")[0]          # on s'arrete a la fin de la phrase
    nom = " ".join(nom.split()[:4]).strip(" .!?,\"'«»")                  # et au plus 4 mots
    nom = re.sub(r"^(?:nomm[ée]|appel[ée]|qui s'appelle)\s+", "", nom).strip()
    bureau = _dossier_bureau()
    try:
        noms = os.listdir(bureau)
    except Exception:
        parler("Je n'arrive pas à lire ton bureau, Virus.")
        return
    nom_brut = nom
    nom = re.sub(r"^(?:(?:de|du|des|le|la|un|une)\s+|(?:d'|l'))", "", nom, flags=re.I).strip()   # "dossier de test" -> "test"
    cible = []
    for essai in dict.fromkeys((nom, nom_brut)):
        cible = [n for n in noms if n.lower() == essai.lower()] or [n for n in noms if n.lower() == essai.lower() + ".txt"]
        if not cible and len(essai) >= 4:
            cible = [n for n in noms if n.lower().startswith(essai.lower()) and not n.lower().endswith((".lnk", ".url"))]
        if cible:
            nom = essai
            break
    if len(cible) != 1:
        parler("Je ne trouve pas « %s » sur ton bureau, Virus." % nom if not cible else
               "Plusieurs éléments ressemblent à %s, Virus. Dis-moi le nom exact." % nom)
        return
    cible = cible[0]
    chemin = os.path.join(bureau, cible)
    bas = cible.lower()
    if bas.endswith((".lnk", ".url")) or bas in _PROTEGES_BUREAU or bas.startswith("projet jeu"):
        parler("Je ne supprime pas %s, Virus : c'est un raccourci ou un dossier important." % cible)
        return
    suite = ""
    if os.path.isdir(chemin):
        try:
            n = len(os.listdir(chemin))
            suite = (" Il contient %d éléments." % n) if n else " Il est vide."
        except Exception:
            pass

    def faire():
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; $p='%s'; " % chemin.replace("'", "''") +
              ("[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($p,'OnlyErrorDialogs','SendToRecycleBin')"
               if os.path.isdir(chemin) else
               "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($p,'OnlyErrorDialogs','SendToRecycleBin')"))
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000, timeout=60)
        if os.path.exists(chemin):
            log("Suppression echouee :", chemin)
            parler("Je n'ai pas réussi à supprimer %s, Virus. Il est peut-être ouvert quelque part." % cible)
        else:
            log("Mis a la corbeille :", chemin)
            parler("C'est fait, %s est à la corbeille. Tu peux le récupérer si besoin." % cible)

    _a_confirmer["action"] = faire
    _a_confirmer["expire"] = time.time() + 60
    parler("Tu confirmes que je mets %s à la corbeille, Virus ?%s" % (cible, suite))


# ---------------------------------------------------------------------------
# CODE : Jarvis charge le modele specialise (Qwen2.5-Coder 7B), ecrit le programme dans le langage demande,
# verifie la syntaxe quand c'est possible SANS jamais le lancer, le range dans Assistant-PC\code_jarvis,
# puis recharge son modele leger.
# ---------------------------------------------------------------------------
DOSSIER_CODE = os.path.join(os.path.dirname(DOSSIER_SCRIPTS), "code_jarvis")
MODELE_CODE_CLES = ("qwen2.5-coder-7b-instruct", "lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF")
# (mots a reconnaitre, nom, extension, debut de commentaire, fin de commentaire)
_LANGAGES = (
    (r"c#|c sharp|csharp|c dièse|c diese|unity", "C#", ".cs", "// ", ""),
    (r"c\+\+|c plus plus", "C++", ".cpp", "// ", ""),
    (r"typescript", "TypeScript", ".ts", "// ", ""),
    (r"javascript|java script|\bjs\b|node", "JavaScript", ".js", "// ", ""),
    (r"powershell|power shell", "PowerShell", ".ps1", "# ", ""),
    (r"batch|fichier bat|\.bat\b", "Batch Windows", ".bat", "REM ", ""),
    (r"html|page web|site web", "HTML", ".html", "<!-- ", " -->"),
    (r"\bcss\b", "CSS", ".css", "/* ", " */"),
    (r"\bjava\b", "Java", ".java", "// ", ""),
    (r"\blua\b|roblox", "Lua", ".lua", "-- ", ""),
    (r"\bsql\b", "SQL", ".sql", "-- ", ""),
    (r"\bphp\b", "PHP", ".php", "// ", ""),
    (r"\brust\b", "Rust", ".rs", "// ", ""),
    (r"\bbash\b|shell linux", "Bash", ".sh", "# ", ""),
)


def _langage_demande(demande):
    d = demande.lower()
    for motif, nom, ext, deb, fin in _LANGAGES:
        if re.search(motif, d):
            return nom, ext, deb, fin
    return "Python", ".py", "# ", ""


def _verifier_syntaxe(nom, chemin, code):
    """Renvoie (verifie: bool, erreur: str). Jamais d'execution du programme : analyse de la syntaxe seulement."""
    if nom == "Python":
        try:
            compile(code, chemin, "exec")
            return True, ""
        except SyntaxError as e:
            return True, "ligne %s : %s" % (e.lineno, e.msg)
    if nom == "PowerShell":
        ps = ("$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,[ref]$e); "
              "if($e){ $e | ForEach-Object { $_.Message }; exit 1 }" % chemin.replace("'", "''"))
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=0x08000000, timeout=60)
        return True, ("" if r.returncode == 0 else (r.stdout or r.stderr).strip()[:150])
    if nom == "JavaScript" and shutil.which("node"):
        r = subprocess.run(["node", "--check", chemin], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=0x08000000, timeout=60)
        return True, ("" if r.returncode == 0 else r.stderr.strip()[-150:])
    return False, ""


_dernier_code = {}      # dernier programme ecrit (pour "relis avec Mistral")


def _proposer_relecture(nom, demande, code, base, ext, ia_imposee=None):
    """Apres l'ecriture : si Virus dit oui, Gemini (en ligne) relit le code et renvoie une version corrigee. Jamais lance."""
    ct = _module("chercheur_technique")
    try:
        if ct is None or not ct.gemini_disponible():
            return
    except Exception:
        return
    if ia_imposee:
        parler("D'accord, je demande à %s." % ia_imposee)
    else:
        if not _demander_oui_non("Tu veux que Gemini relise et corrige ce programme, Virus ? Il verra ta demande et le code. Si Gemini ne répond pas, je demanderai à Mistral.", 60):
            return
        parler("D'accord, je demande à Gemini.")
    stop = _progression()
    try:
        nouveau, lecon = ct.relire_code_gemini(nom, demande, code, ia=(ia_imposee.lower() if ia_imposee else None))
    except Exception as e:
        log("Relecture en ligne impossible :", str(e)[:300])
        parler("Aucune IA en ligne n'a pu relire le code, Virus. Je garde ma version.")
        return
    finally:
        stop.set()
    ia = getattr(ct, "IA_UTILISEE", "Gemini")
    if nouveau.strip() == code.strip():
        parler(ia + " a relu le code et n'a rien changé, Virus. Ma version est bonne.")
        return
    _, _, deb, fin = _langage_demande(demande)
    partiel = len(nouveau.strip()) < 0.6 * len(code.strip())      # l'IA n'a renvoye qu'un morceau du programme
    if not partiel and ext.lower() in (".html", ".htm"):          # page HTML : l'enveloppe <html> du fichier d'origine a disparu
        partiel = ("<html" in code.lower() or "<!doctype" in code.lower()) and not ("<html" in nouveau.lower() or "<!doctype" in nouveau.lower())
    chemin2 = os.path.join(DOSSIER_CODE, base + ("_extrait_" if partiel else "_relu_") + ia.lower() + ext)
    with open(chemin2, "w", encoding="utf-8") as f:
        f.write("%sDemande : %s%s\n%s%s NON lancé : relis-le avant de l'exécuter.%s\n\n%s\n" % (
            deb, demande[:150].replace("\n", " "), fin, deb,
            "EXTRAIT seulement : %s n'a renvoyé qu'une partie du programme." % ia if partiel else "Relu et corrigé par %s." % ia, fin, nouveau))
    verifie, err = _verifier_syntaxe(nom, chemin2, nouveau)
    log("Code relu par", ia, ":", chemin2, "| syntaxe :", ("erreur " + err) if err else ("ok" if verifie else "non verifiee"))
    retenu = False
    if lecon:
        try:
            retenu = ct.noter_lecon(nom, lecon)
            log("Lecon retenue :", nom, lecon)
        except Exception:
            log("Lecon non enregistree :", traceback.format_exc())
    fin_msg = " J'ai aussi retenu une leçon pour mes prochains programmes." if retenu else ""
    if partiel:
        parler(ia + " ne m'a renvoyé qu'un morceau du programme, Virus, pas le fichier complet. Je l'ai gardé à part dans le dossier code Jarvis, avec extrait " + ia + " dans le nom. Ma version reste la version complète." + fin_msg)
    elif err:
        parler(ia + " m'a renvoyé une version corrigée, Virus, mais elle garde une erreur de syntaxe. Elle est dans le dossier code Jarvis, avec relu " + ia + " dans le nom." + fin_msg)
    else:
        parler("C'est fait, Virus. " + ia + " a corrigé le programme. Sa version est dans le dossier code Jarvis, avec relu " + ia + " dans le nom. Je garde aussi la mienne." + fin_msg)


def _ecrire_code(demande):
    global lm_changement
    nom, ext, deb, fin = _langage_demande(demande)
    parler("Je passe sur mon modèle de code, Virus. Ça prend un petit moment.")
    stop = _progression()
    erreur_syntaxe, verifie, chemin = "", False, None
    code, base = "", ""
    try:
        lm_changement = True
        mode = "off" if _unity_ouvert() else "max"
        subprocess.run("lms unload --all", shell=True, creationflags=0x08000000, timeout=90)
        charge = False
        for cle in MODELE_CODE_CLES:
            r = subprocess.run("lms load %s -y --identifier coder --gpu %s --context-length 4096" % (cle, mode),
                               shell=True, creationflags=0x08000000, timeout=240, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode == 0:
                charge = True
                break
        if not charge:
            log("Code : modele de code impossible a charger")
            parler("Je n'arrive pas à charger mon modèle de code, Virus. Je n'ai rien écrit.")
            return
        consigne = ("Tu es un développeur expérimenté en %s. Écris UN fichier complet et fonctionnel pour cette demande, "
                    "avec des commentaires courts en français. Réponds uniquement avec le code dans un seul bloc de code." % nom)
        try:
            ct0 = _module("chercheur_technique")
            lecons = ct0.lire_lecons(nom) if ct0 is not None else []
        except Exception:
            lecons = []
        if lecons:
            consigne += " Leçons apprises à respecter absolument : " + " ".join("- " + l for l in lecons)
        messages = [{"role": "system", "content": consigne}, {"role": "user", "content": demande}]
        os.makedirs(DOSSIER_CODE, exist_ok=True)
        base = "script_%s" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        chemin = os.path.join(DOSSIER_CODE, base + ext)
        entete = "%sDemande : %s%s\n%sÉcrit par Jarvis (%s). NON lancé : relis-le avant de l'exécuter.%s\n\n" % (
            deb, demande[:150].replace("\n", " "), fin, deb, nom, fin)
        for essai in (1, 2):
            rr = requests.post(LM_URL, json={"model": "coder", "messages": messages, "temperature": 0.2, "max_tokens": 1500},
                               proxies={"http": None, "https": None}, timeout=420)
            texte = rr.json()["choices"][0]["message"]["content"]
            m = re.search(r"```[\w#+\-]*\s*\n(.*?)```", texte, flags=re.DOTALL)
            code = (m.group(1) if m else texte).strip()
            with open(chemin, "w", encoding="utf-8") as f:
                f.write(entete + code + "\n")
            verifie, erreur_syntaxe = _verifier_syntaxe(nom, chemin, code)
            if not erreur_syntaxe:
                break
            messages += [{"role": "assistant", "content": texte},
                         {"role": "user", "content": "Ce code a une erreur de syntaxe (%s). Corrige-le et renvoie tout le code." % erreur_syntaxe}]
        if erreur_syntaxe:
            os.replace(chemin, os.path.join(DOSSIER_CODE, base + "_A_VERIFIER" + ext))
        log("Code ecrit :", nom, chemin, "| syntaxe :", ("erreur " + erreur_syntaxe) if erreur_syntaxe else ("ok" if verifie else "non verifiee"))
    except Exception:
        log("Erreur code :", traceback.format_exc())
        parler("Je n'ai pas réussi à écrire ce code, Virus.")
        return
    finally:
        stop.set()
        lm_changement = False
        threading.Thread(target=_recharger_lm, args=(not _unity_ouvert(),), name="retour-modele-leger", daemon=True).start()
    nom_parle = nom.replace("C#", "C sharp").replace("C++", "C plus plus")
    if erreur_syntaxe:
        parler("J'ai écrit le programme en %s mais il garde une erreur, Virus. Je l'ai marqué à vérifier dans le dossier code Jarvis." % nom_parle)
    elif verifie:
        parler("C'est prêt, Virus : un programme en %s, dans le dossier code Jarvis. Sa syntaxe est bonne. Je ne l'ai pas lancé." % nom_parle)
    else:
        parler("C'est prêt, Virus : un programme en %s, dans le dossier code Jarvis. Je n'ai pas pu vérifier sa syntaxe et je ne l'ai pas lancé, relis-le avant." % nom_parle)
    if code:
        _dernier_code.clear()
        _dernier_code.update(nom=nom, demande=demande, code=code, base=base, ext=ext)
        try:
            _proposer_relecture(nom, demande, code, base, ext)
        except Exception:
            log("Erreur relecture Gemini :", traceback.format_exc())


def _traiter_probleme_vigie(vg):
    """Virus a dit oui : essais successifs en bac a sable jusqu'a une solution qui marche, puis application, puis rapport."""
    desc = vg._probleme_en_attente.get("description", "")
    err_obj = vg._probleme_en_attente.get("err_obj")
    vg._probleme_en_attente["expire_a"] = 0.0
    if not desc or not err_obj:
        parler("Il n'y a plus de problème en attente, Virus.")
        return
    parler("Je m'en occupe, Virus. Je teste des solutions en bac à sable jusqu'à en trouver une qui marche.")
    stop = _progression()
    try:
        ct = _module("chercheur_technique")
        if ct is None:
            parler("Le module de réparation est introuvable, Virus.")
            return
        ok, resume = ct.boucle_reparation(desc, err_obj, parler, vg.appliquer_reparation_connue,
                                          apres_capture=lambda: vg.fermer_fenetre(desc), confirmer_fn=_demander_oui_non)
    except Exception:
        log("Erreur reparation :", traceback.format_exc())
        ok, resume = False, "Une erreur est survenue pendant la réparation."
    finally:
        stop.set()
    log("Vigie : reparation", "reussie" if ok else "echouee", "->", resume)
    if ok:
        parler("Rapport, Virus : j'ai trouvé une solution, testée en bac à sable, et je l'ai appliquée. " + resume)
        return
    try:
        peut_demander = ct.gemini_disponible()
    except Exception:
        peut_demander = False
    if not peut_demander:
        parler("Rapport, Virus : je n'ai pas réussi à trouver de solution sûre. Je n'ai rien modifié sur ton PC. Regarde la fiche sur le bureau.")
        return

    def faire_en_ligne():
        parler("Je demande à Gemini, Virus. Je lui envoie seulement le titre de l'erreur, pas ton écran.")
        stop2 = _progression()
        try:
            ok2, res2 = ct.boucle_reparation(desc, err_obj, parler, vg.appliquer_reparation_connue, en_ligne=True, essais_max=3,
                                                confirmer_fn=_demander_oui_non)
        except Exception:
            log("Erreur Gemini :", traceback.format_exc())
            ok2, res2 = False, ""
        finally:
            stop2.set()
        log("Vigie : aide en ligne", "reussie" if ok2 else "echouee", "->", res2)
        if ok2:
            parler("Rapport, Virus : la solution de " + getattr(ct, "IA_UTILISEE", "Gemini") + " a passé le test en bac à sable et je l'ai appliquée. " + res2)
        else:
            parler("Rapport, Virus : même avec Gemini, aucune solution sûre. Je n'ai rien modifié sur ton PC. Regarde la fiche sur le bureau.")

    _a_confirmer["action"] = faire_en_ligne
    _a_confirmer["expire"] = time.time() + 90
    parler("Je n'y arrive pas tout seul, Virus. Je peux demander à Gemini en ligne ? Il ne recevra que le titre de l'erreur.")



# ----------------------------------------------------------------------------
# DISCORD : envoyer un message a un contact (toujours avec confirmation a voix haute)
# ----------------------------------------------------------------------------
# nom dit a voix haute (sans accents) -> (nom parle, texte tape dans la recherche de Discord)
_CONTACTS_DISCORD = {}  # vide : chacun met ses contacts dans reglages_assistant.json


def _contacts_discord():
    """Contacts par defaut + ceux ajoutes dans reglages_assistant.json : "contacts_discord": {"maman": ["Maman", "pseudo_discord"]}."""
    c = dict(_CONTACTS_DISCORD)
    import json
    try:
        with open(os.path.join(os.path.dirname(LOG_FILE), "reglages_assistant.json"), encoding="utf-8") as f:
            for k, v in (json.load(f).get("contacts_discord") or {}).items():
                if isinstance(v, (list, tuple)) and len(v) == 2:
                    c[_sans_accents(k).strip()] = (str(v[0]), str(v[1]))
    except Exception:
        pass
    return c


def _chemin_processus(hwnd):
    """Chemin complet du programme qui possede la fenetre (minuscules), ou ''."""
    try:
        k = ctypes.windll.kernel32
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(520)
        n = ctypes.c_ulong(520)
        ok = k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
        k.CloseHandle(h)
        return buf.value.lower() if ok else ""
    except Exception:
        return ""


def _nom_processus(hwnd):
    return os.path.basename(_chemin_processus(hwnd))


def _fenetre_discord():
    """Fenetre principale de Discord (visible, avec un titre), ou None."""
    u = ctypes.windll.user32
    res = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd) > 0 and _nom_processus(hwnd) == "discord.exe":
            res.append(hwnd)
        return True
    u.EnumWindows(proto(cb), 0)
    return res[0] if res else None


def _discord_devant():
    h = _fenetre_discord()
    return bool(h) and ctypes.windll.user32.GetForegroundWindow() == h


class _KBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _UNION_INPUT(ctypes.Union):
    _fields_ = [("ki", _KBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _UNION_INPUT)]


def _taper_texte(texte):
    """Tape le texte lettre par lettre (accents compris), comme au clavier."""
    for ch in texte:
        for flags in (0x0004, 0x0004 | 0x0002):      # appui puis relachement, en mode "caractere unicode"
            i = _INPUT(1, _UNION_INPUT(ki=_KBDINPUT(0, ord(ch), flags, 0, None)))
            ctypes.windll.user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT))
        time.sleep(0.012)


def _touche(vk):
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.04)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def _envoyer_discord(recherche, message):
    """Ouvre la conversation avec 'recherche' dans Discord et envoie 'message'. Renvoie 'ok' ou une raison d'echec."""
    u = ctypes.windll.user32
    with _verrou_actions:
        h = _fenetre_discord()
        ouvert_par_moi = not h
        if not h:
            try:
                maj = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Discord", "Update.exe")
                if os.path.exists(maj):
                    subprocess.Popen([maj, "--processStart", "Discord.exe"])
                    for _ in range(40):
                        time.sleep(0.5)
                        h = _fenetre_discord()
                        if h:
                            time.sleep(3.0)
                            break
            except Exception:
                pass
        if not h:       # autre facon d'ouvrir Discord : son lien officiel discord://
            try:
                os.startfile("discord://-/channels/@me")
                for _ in range(40):
                    time.sleep(0.5)
                    h = _fenetre_discord()
                    if h:
                        time.sleep(3.0)
                        break
            except Exception:
                pass
        if not h:
            return "Discord n'est pas ouvert et je n'arrive pas à le lancer"
        if h and ouvert_par_moi and _discord_maj_en_attente():      # Discord vient de s'ouvrir avec une mise a jour prete : je la fais
            log("Discord : ouvert par moi, mise a jour automatique")
            _appliquer_maj_discord()
            h = _fenetre_discord()
            if not h:
                return "Discord n'est pas revenu après sa mise à jour"
        u.keybd_event(0x12, 0, 0, 0)
        u.keybd_event(0x12, 0, 2, 0)
        u.ShowWindow(h, 3)
        u.SetForegroundWindow(h)
        time.sleep(0.8)
        if not _discord_devant():
            return "je n'arrive pas à mettre Discord devant"
        u.keybd_event(0x11, 0, 0, 0)            # Ctrl+K : recherche rapide de Discord
        _touche(0x4B)
        u.keybd_event(0x11, 0, 2, 0)
        time.sleep(0.7)
        _taper_texte(recherche)
        time.sleep(1.1)
        if not _discord_devant():
            return "Discord a perdu le focus"
        _touche(0x0D)                           # Entree : ouvre la conversation
        time.sleep(1.2)
        if not _discord_devant():
            return "Discord a perdu le focus"
        _taper_texte(message)
        time.sleep(0.4)
        if not _discord_devant():
            return "Discord a perdu le focus"
        _touche(0x0D)                           # Entree : envoie
        time.sleep(0.5)
    return "ok"



# ----------------------------------------------------------------------------
# DISCORD : mise a jour (Discord telecharge seul ses mises a jour, mais ne les applique qu'au redemarrage)
# ----------------------------------------------------------------------------
def _dossier_discord():
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Discord")


def _version_de(chemin):
    m = re.search(r"app-(\d+(?:\.\d+)*)", chemin or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def _discord_maj_en_attente():
    """(version en cours, version prete) si Discord tourne avec une version plus ancienne que celle deja telechargee, sinon None."""
    try:
        h = _fenetre_discord()
        if not h:
            return None
        en_cours = _version_de(_chemin_processus(h))
        if en_cours is None:
            return None
        base = _dossier_discord()
        vers = [v for v in (_version_de(d) for d in os.listdir(base) if d.startswith("app-")) if v]
        if vers and max(vers) > en_cours:
            return en_cours, max(vers)
    except Exception:
        log("Discord : verification de mise a jour impossible :", traceback.format_exc())
    return None


def _lancer_discord(attente=30):
    """Lance Discord (dernier dossier installe) et attend sa fenetre. Renvoie la fenetre ou None."""
    maj = os.path.join(_dossier_discord(), "Update.exe")
    try:
        if os.path.exists(maj):
            subprocess.Popen([maj, "--processStart", "Discord.exe"])
        else:
            os.startfile("discord://-/channels/@me")
    except Exception:
        log("Discord : lancement impossible :", traceback.format_exc())
        return None
    for _ in range(attente * 2):
        time.sleep(0.5)
        h = _fenetre_discord()
        if h:
            time.sleep(3.0)
            return h
    return None


def _appliquer_maj_discord():
    """Ferme Discord completement puis le relance : la version telechargee est alors utilisee. Renvoie True si c'est verifie."""
    try:
        subprocess.run(["taskkill", "/IM", "Discord.exe", "/F", "/T"], capture_output=True, creationflags=0x08000000, timeout=20)
        for _ in range(20):
            time.sleep(0.5)
            if not _processus_present("Discord.exe"):
                break
        h = _lancer_discord()
        ok = bool(h) and _discord_maj_en_attente() is None
        log("Discord : mise a jour appliquee :", ok)
        return ok
    except Exception:
        log("Erreur mise a jour Discord :", traceback.format_exc())
        return False


def _commande_maj_discord(dem):
    """'fais la mise a jour de Discord' / 'y a-t-il une mise a jour Discord ?'"""
    if "discord" not in dem or not _contient(dem, "mise à jour", "mise a jour", "mises à jour", "mets à jour", "mets a jour", "met à jour",
                                              "met a jour", "mettre à jour", "mettre a jour", "update", "actualise", "mise à niveau"):
        return False
    if _fenetre_discord() is None:
        parler("Discord est fermé. Je l'ouvre pour voir s'il a une mise à jour.")
        with _verrou_actions:
            h = _lancer_discord()
        if not h:
            parler("Je n'arrive pas à ouvrir Discord, Virus.")
            return True
    etat = _discord_maj_en_attente()
    if etat is None:
        parler("Discord est ouvert et il n'a pas de mise à jour prête pour l'instant, Virus. S'il en télécharge une, je te le dirai.")
        return True
    parler("Une mise à jour de Discord est prête. Je ferme Discord et je le relance.")
    with _verrou_actions:
        ok = _appliquer_maj_discord()
    parler("Discord est mis à jour, Virus." if ok else "Discord est relancé, mais je ne suis pas sûr que la mise à jour soit passée.")
    return True


def _surveiller_discord():
    """Quand Discord s'ouvre (par toi ou par moi), je regarde s'il a une mise a jour prete et je te demande si je la fais."""
    etait_ouvert, demande_pour = False, None
    while True:
        try:
            time.sleep(15)
            ouvert = _fenetre_discord() is not None
            if ouvert and not etait_ouvert:
                time.sleep(25)          # on laisse Discord finir de demarrer
            etait_ouvert = ouvert
            if not ouvert:
                demande_pour = None
                continue
            etat = _discord_maj_en_attente()
            if etat and etat != demande_pour and not en_parole:
                demande_pour = etat
                log("Discord : mise a jour prete", etat)
                if _demander_oui_non("Une mise à jour de Discord est prête, Virus. Je la fais maintenant ?"):
                    with _verrou_actions:
                        ok = _appliquer_maj_discord()
                    parler("Discord est mis à jour, Virus." if ok else "Discord est relancé, mais je ne suis pas sûr que la mise à jour soit passée.")
                    etait_ouvert = _fenetre_discord() is not None
        except Exception:
            log("Erreur surveillance Discord :", traceback.format_exc())
            time.sleep(60)


def _commande_ouvrir_discord(dem):
    """'ouvre Discord' : l'ouvre pour de vrai, verifie, et applique une mise a jour prete (c'est a l'ouverture)."""
    if "discord" not in dem or not _contient(dem, "ouvre", "ouvrir", "lance", "lancer", "démarre", "demarre", "allume"):
        return False
    if _contient(dem, "message", "mise à jour", "mise a jour", "mets à jour", "met à jour", "update", "ferme", "volume", "son "):
        return False
    h = _fenetre_discord()
    if h:
        u = ctypes.windll.user32
        u.keybd_event(0x12, 0, 0, 0)
        u.keybd_event(0x12, 0, 2, 0)
        u.ShowWindow(h, 3)
        u.SetForegroundWindow(h)
        parler("Discord était déjà ouvert, Virus. Je l'ai mis devant.")
        return True
    parler("J'ouvre Discord.")
    with _verrou_actions:
        h = _lancer_discord()
        if not h:
            log("Discord : ouverture ratee")
            parler("Je n'ai pas réussi à ouvrir Discord, Virus.")
            return True
        if _discord_maj_en_attente():
            log("Discord : ouvert par moi, mise a jour automatique")
            parler("Discord a une mise à jour prête, je la fais.")
            ok = _appliquer_maj_discord()
            parler("Discord est mis à jour et ouvert, Virus." if ok else "Discord est ouvert, mais je ne suis pas sûr que la mise à jour soit passée.")
            return True
    parler("Discord est ouvert, Virus.")
    return True


def _commande_discord(txt, dem):
    """'envoie un message a ma femme sur Discord : je suis en retard'. Renvoie True si la phrase etait une commande Discord."""
    if "discord" not in dem:
        return False
    m = re.search(r"(?:envoi\w*|écris|ecris|dis|dit|texte|message)\b.*?\b(?:à|a|au)\s+(?P<c>.+?)\s+(?:sur|dans|via|par)\s+(?:le\s+)?discord\s*[,:;.\-]*\s*(?:que\s+|qu'|:\s*)?(?P<m>.*\w.*)$",
                  txt.replace("’", "'"), flags=re.I | re.S)
    if not m:
        # autre ordre : "envoie le message Bonjour sur Discord à Marie"
        m = re.search(r"(?:envoi\w*|écris|ecris|dis|dit|texte)\b\s*(?:le\s+|un\s+|ce\s+)?(?:message|texte|sms)?\s*[,:;.\-]*\s*(?:que\s+|qu')?(?P<m>.+?)\s+(?:sur|dans|via|par)\s+(?:le\s+)?discord\s+(?:à|a|au|pour)\s+(?P<c>.+?)\s*[.!?]*$",
                      txt.replace("’", "'"), flags=re.I | re.S)
    if not m:
        # 3e ordre : "envoie le message bonjour à tout le groupe dans Discord"
        m = re.search(r"(?:envoi\w*|écris|ecris|dis|dit|texte)\b\s*(?:le\s+|un\s+|ce\s+)?(?:message|texte|sms)?\s*[,:;.\-]*\s*(?:que\s+|qu')?(?P<m>.+?)\s+(?:à|a|au|pour)\s+(?P<c>.+?)\s+(?:sur|dans|via|par)\s+(?:le\s+)?discord\b",
                      txt.replace("’", "'"), flags=re.I | re.S)
    if not m:
        return False
    qui = _sans_accents(m.group("c")).strip(" .!?,;")
    msg = m.group("m").strip(" \n\t")
    contacts = _contacts_discord()
    cible = None
    for cle in sorted(contacts, key=len, reverse=True):
        if cle in qui:
            cible = contacts[cle]
            break
    if cible is None:
        import difflib
        for cle in contacts:
            if difflib.SequenceMatcher(None, _norm_nom(cle), _norm_nom(qui)).ratio() >= 0.8:
                cible = contacts[cle]
                break
    if cible is None:
        log("Discord : contact inconnu entendu :", qui)
        parler("Je ne connais pas « %s » dans tes contacts Discord, Virus." % qui)
        return True
    if len(msg) < 2:
        parler("Je n'ai pas compris le message à envoyer, Virus.")
        return True
    msg = msg[0].upper() + msg[1:] if msg[0].islower() and not msg.startswith("http") else msg
    log("Discord : demande d'envoi a", cible[0], "|", msg[:60])
    if not _demander_oui_non("J'envoie à %s sur Discord : %s. Je confirme ?" % (cible[0], msg)):
        parler("D'accord, je n'envoie rien.")
        return True
    res = _envoyer_discord(cible[1], msg)
    log("Discord : resultat :", res)
    if res == "ok":
        parler("Message envoyé à %s, Virus." % cible[0])
    else:
        parler("Je n'ai rien envoyé : %s." % res)
    return True



# ---------- "ouvre X" : retrouve le programme meme si Whisper l'ecrit de travers ----------
_cache_progs = {"t": 0, "liste": []}


def _norm_nom(x):
    import unicodedata
    x = unicodedata.normalize("NFD", x.lower())
    x = "".join(c for c in x if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", x)


def _liste_programmes():
    """Raccourcis du bureau + menu Demarrer (rafraichi toutes les 2 minutes)."""
    if time.time() - _cache_progs["t"] < 120 and _cache_progs["liste"]:
        return _cache_progs["liste"]
    res = {}
    base = os.path.expanduser("~")
    bureaux = [os.path.join(base, "Desktop"), os.path.join(base, "OneDrive", "Desktop"),
               os.path.join(base, "OneDrive", "Bureau"), os.path.join(os.environ.get("PUBLIC", "C:\\Users\\Public"), "Desktop")]
    for d in bureaux:
        try:
            for nom in os.listdir(d):
                ch = os.path.join(d, nom)
                stem, ext = os.path.splitext(nom)
                if os.path.isdir(ch):
                    stem = nom
                elif ext.lower() not in (".lnk", ".url", ".exe", ".bat"):
                    continue
                if stem and stem.lower() != "desktop":
                    res.setdefault(stem, (ch, 0.04))
        except Exception:
            pass
    menus = [os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
             os.path.join(os.environ.get("PROGRAMDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")]
    for m in menus:
        try:
            for racine, _, fichiers in os.walk(m):
                for nom in fichiers:
                    stem, ext = os.path.splitext(nom)
                    if ext.lower() not in (".lnk", ".url"):
                        continue
                    if re.search(r"d[eé]sinstall|uninstall|readme|aide|help|licen", stem.lower()):
                        continue
                    res.setdefault(stem, (os.path.join(racine, nom), 0.0))
        except Exception:
            pass
    _cache_progs["liste"] = [(n, c, b) for n, (c, b) in res.items()]
    _cache_progs["t"] = time.time()
    return _cache_progs["liste"]


def _prompt_vocab():
    """Noms de tes raccourcis : donnes a Whisper pour qu'il les ecrive bien."""
    try:
        noms = [n for n, _, b in _liste_programmes() if b > 0 and len(n) < 30][:15]
    except Exception:
        noms = []
    return ", ".join(noms)


def _fenetres_visibles():
    u = ctypes.windll.user32
    res = set()

    def cb(h, _):
        try:
            if u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0:
                res.add(h)
        except Exception:
            pass
        return True
    P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    u.EnumWindows(P(cb), 0)
    return res


def _meilleurs_programmes(cible):
    import difflib
    brut = _norm_nom(cible)
    sans = _norm_nom(re.sub(r"^(?:des|de|du|le|la|les|un|une)\s+", "", cible))
    vars_ = {v for v in (brut, sans) if len(v) >= 3}
    res = []
    for nom, chemin, bonus in _liste_programmes():
        n = _norm_nom(nom)
        if len(n) < 3:
            continue
        sc = 0.0
        for v in vars_:
            if len(v) >= 4 and len(n) >= 4 and (n in v or v in n):
                sc = max(sc, 0.95)
            sc = max(sc, difflib.SequenceMatcher(None, v, n).ratio())
        res.append((sc + (bonus if sc >= 0.5 else 0), nom, chemin))
    res.sort(reverse=True)
    return res[:3]



_EXE_PROTEGES = {"explorer.exe", "python.exe", "pythonw.exe", "py.exe", "cmd.exe", "conhost.exe", "powershell.exe", "pwsh.exe",
                 "svchost.exe", "wscript.exe", "cscript.exe", "taskmgr.exe", "wt.exe", "windowsterminal.exe", "openconsole.exe",
                 "dwm.exe", "csrss.exe", "winlogon.exe", "services.exe", "lsass.exe", "system", "runtimebroker.exe",
                 "applicationframehost.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
                 "sihost.exe", "ctfmon.exe", "fontdrvhost.exe", "wsl.exe", "wslhost.exe", "msedgewebview2.exe", "backgroundtaskhost.exe"}
_FICHIER_PROGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "programmes_ouverts.json")


def _lire_progs():
    try:
        import json
        with open(_FICHIER_PROGS, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _noms_processus():
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=0x08000000, timeout=15)
        return {l.split('","')[0].strip('"').lower() for l in (r.stdout or "").splitlines() if l.strip()}
    except Exception:
        return set()


def _exe_du_raccourci(chemin):
    """Nom du programme (.exe) que lance un raccourci ; None si on ne sait pas."""
    try:
        if chemin.lower().endswith(".exe"):
            return os.path.basename(chemin).lower()
        if chemin.lower().endswith(".lnk"):
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "(New-Object -ComObject WScript.Shell).CreateShortcut('%s').TargetPath" % chemin.replace("'", "''")],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               creationflags=0x08000000, timeout=15)
            t = (r.stdout or "").strip()
            if t.lower().endswith(".exe"):
                return os.path.basename(t).lower()
    except Exception:
        pass
    return None


def _noter_ouverture(nom, chemin, av_proc):
    """Retient quel(s) programme(s) se sont lances quand on a ouvert 'nom' (sert pour le fermer plus tard)."""
    try:
        import json
        exes = set(x for x in (_noms_processus() - av_proc) if x not in _EXE_PROTEGES)
        t = _exe_du_raccourci(chemin)
        if t and t not in _EXE_PROTEGES:
            exes.add(t)
        if not exes:
            return
        d = _lire_progs()
        d[nom] = sorted(exes)
        with open(_FICHIER_PROGS, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        log("Ouvre : programmes retenus pour", nom, ":", sorted(exes))
    except Exception:
        log("Ouvre : note impossible", traceback.format_exc())


def _fermer_programme(dem_f):
    """'ferme X' pour n'importe quel programme de ton PC (meme ecriture approximative). True si on a repondu."""
    m = re.search(r"\b(?:ferme|fermes|fermer|quitte|quitter|éteins|eteins|éteindre|eteindre|éteint|arrête|arrete|arrêter|arreter|stoppe|stopper)\b\s*(.*)$", dem_f)
    if not m:
        return False
    cible = re.sub(r"\b(?:sur|dans|depuis)\s+(?:mon|le|ma|l')?\s*(?:bureau|écran|ecran|pc|ordinateur)\b", " ", m.group(1))
    cible = re.sub(r"\b(?:moi|s'il te plaît|s'il te plait|le dossier|l'application|le programme|le logiciel|le raccourci|dossier|application|programme|logiciel|raccourci|la fenêtre|la fenetre|fenêtre|fenetre)\b", " ", cible)
    cible = re.sub(r"^(?:le|la|les|l')\s*", "", cible.strip()).strip()
    if re.fullmatch(r"(?:navigateur(?: web| internet)?|browser|internet)", cible, re.I):
        # "ferme le navigateur" : on ferme celui qui est vraiment ouvert, quel qu'il soit (pas un nom devine)
        _nav = ["chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe"]
        _res = [(x, _fermer_application(x)) for x in _nav]
        log("Ferme navigateur :", _res)
        if any(r == "fermee" for _x, r in _res) and not any(r == "echec" for _x, r in _res):
            parler("Le navigateur est fermé, %s." % NOM_USER)
        elif all(r == "absente" for _x, r in _res):
            parler("Aucun navigateur n'est ouvert, %s." % NOM_USER)
        else:
            parler("Le navigateur ne veut pas se fermer, %s." % NOM_USER)
        return True
    if len(cible) < 3:
        return False
    top = _meilleurs_programmes(cible)
    log("Ferme : '%s' -> %s" % (cible, [(round(a, 2), b) for a, b, _ in top]))
    if not top or top[0][0] < 0.7:
        return False
    sc, nom, chemin = top[0]
    if sc < 0.8 and not _demander_oui_non("Tu veux fermer %s ?" % nom):
        parler("D'accord, je ne ferme rien, Virus.")
        return True
    exes = [x for x in _lire_progs().get(nom, []) if x not in _EXE_PROTEGES]
    t = _exe_du_raccourci(chemin)
    if t and t not in _EXE_PROTEGES and t not in exes:
        exes.append(t)
    if not exes:
        parler("Je ne sais pas quel programme fermer pour %s, Virus. Ouvre-le d'abord avec moi, et je saurai." % nom)
        return True
    res = [_fermer_application(x) for x in exes]
    log("Ferme", nom, exes, res)
    if "fermee" in res and "echec" not in res:
        parler("%s est fermé, Virus." % nom)
    elif all(r == "absente" for r in res):
        parler("%s n'est pas ouvert, Virus." % nom)
    else:
        parler("%s ne veut pas se fermer, Virus." % nom)
    return True


# Sites tres courants : "ouvre Amazon" ouvre la page dans le navigateur (Jarvis n'achete rien, il ouvre seulement la page)
_SITES_CONNUS = (
    (("amazon", "amazone", "amazonne"), "Amazon", "https://www.amazon.fr"),
    (("google", "gogol", "goggle"), "Google", "https://www.google.fr"),
    (("youtube", "you tube", "youtub"), "YouTube", "https://www.youtube.com"),
    (("gmail", "g mail", "jimail", "mail google"), "Gmail", "https://mail.google.com"),
    (("facebook", "face book"), "Facebook", "https://www.facebook.com"),
    (("leboncoin", "le bon coin", "bon coin"), "Leboncoin", "https://www.leboncoin.fr"),
    (("ebay", "e bay"), "eBay", "https://www.ebay.fr"),
    (("wikipedia", "wikipédia"), "Wikipédia", "https://fr.wikipedia.org"),
    (("cdiscount", "c discount"), "Cdiscount", "https://www.cdiscount.com"),
    (("aliexpress", "ali express"), "AliExpress", "https://fr.aliexpress.com"),
    (("vinted",), "Vinted", "https://www.vinted.fr"),
    (("instagram",), "Instagram", "https://www.instagram.com"),
    (("tiktok", "tik tok"), "TikTok", "https://www.tiktok.com"),
    (("twitter",), "X", "https://x.com"),
    (("la poste", "laposte"), "La Poste", "https://www.laposte.fr"),
    (("ameli",), "Ameli", "https://www.ameli.fr"),
    (("france travail",), "France Travail", "https://www.francetravail.fr"),
)


def _ouvrir_site_connu(cible):
    """Ouvre un site courant (ou une adresse comme exemple.fr) dans le navigateur. Rend True si c'est fait ou tente, False si inconnu."""
    c = " " + re.sub(r"\s+", " ", (cible or "").lower()).strip() + " "
    url, nom = None, None
    m = re.fullmatch(r"\s*(?:www\.)?([a-z0-9][a-z0-9\-]*(?:\.[a-z0-9\-]+)*\.(?:fr|com|org|net|be|eu|ch|io))(/\S*)?\s*", c)
    if m:
        url, nom = "https://" + m.group(1) + (m.group(2) or ""), m.group(1)
    else:
        for mots, joli, lien in _SITES_CONNUS:
            if any((" " + mot + " ") in c or c.strip().startswith(mot + " ") or c.strip() == mot for mot in mots):
                url, nom = lien, joli
                break
    if not url:
        return False
    log("Ouvre : site connu", nom, "->", url)
    parler("J'ouvre %s, Virus." % nom)
    try:
        os.startfile(url)
    except Exception:
        log("Ouvre : site impossible a ouvrir", traceback.format_exc())
        parler("Je n'ai pas réussi à ouvrir %s, Virus." % nom)
    return True


def _apprendre_en_fond(dem):
    """Quand Jarvis ne sait pas faire : il s'ecrit un petit programme (sans danger = tout seul, sinon il demande)."""
    try:
        _ap = _module("apprentissage_jarvis")
        if _ap is None:
            raise RuntimeError("module absent")
        threading.Thread(target=_ap.apprendre, args=(dem, parler, log, _demander_oui_non, NOM_USER), name="apprentissage", daemon=True).start()
    except Exception:
        log("Apprentissage : indisponible", traceback.format_exc())
        parler("Ça, je ne sais pas encore le faire, %s." % NOM_USER, debut=True)


def _commande_ouvrir_programme(dem):
    m = re.search(r"\b(?:ouvre|ouvres|ouvrir|lance|lances|lancer|démarre|demarre)\b\s*(.*)$", dem)
    if not m:
        return False
    cible = re.sub(r"\b(?:sur|dans|depuis)\s+(?:mon|le|ma|l')?\s*(?:bureau|écran|ecran|pc|ordinateur)\b", " ", m.group(1))
    cible = re.sub(r"\b(?:moi|s'il te plaît|s'il te plait|le dossier|l'application|le programme|le logiciel|le raccourci|dossier|application|programme|logiciel|raccourci)\b", " ", cible)
    cible = re.sub(r"[,;.!?\-]+", " ", cible).strip()
    cible = re.sub(r"^(?:le|la|les|l')\s*", "", cible).strip()
    if len(cible) < 3:
        return False
    if re.fullmatch(r"(?:navigateur(?: web| internet| par defaut| par d\u00e9faut)?|browser|internet|le web)", cible, re.I):
        try:
            import webbrowser
            webbrowser.open("https://www.google.com")
            log("Ouvre navigateur par defaut")
            parler("J'ouvre ton navigateur, %s." % NOM_USER)
        except Exception:
            log("Ouvre navigateur : echec", traceback.format_exc())
            parler("Je n'ai pas réussi à ouvrir le navigateur, %s." % NOM_USER)
        return True
    top = _meilleurs_programmes(cible)
    log("Ouvre : '%s' -> %s" % (cible, [(round(a, 2), b) for a, b, _ in top]))
    if not top or top[0][0] < 0.55:
        return _ouvrir_site_connu(cible)    # pas un programme : peut-etre un site (Amazon...)
    sc, nom, chemin = top[0]
    if sc < 0.78:
        if not _demander_oui_non("Tu veux dire %s ?" % nom):
            parler("D'accord, je n'ouvre rien, Virus.")
            return True
    avant = _fenetres_visibles()
    av_proc = _noms_processus()
    try:
        with _verrou_actions:
            os.startfile(chemin)
    except Exception:
        log("Ouvre : echec", traceback.format_exc())
        parler("Je n'ai pas réussi à ouvrir %s, Virus." % nom)
        return True
    for _ in range(16):
        time.sleep(0.5)
        if _fenetres_visibles() - avant:
            _noter_ouverture(nom, chemin, av_proc)
            parler("%s est ouvert, Virus." % nom)
            return True
    _noter_ouverture(nom, chemin, av_proc)
    parler("J'ai lancé %s, mais je ne vois pas de nouvelle fenêtre, Virus." % nom)
    return True



# ---------- "streaming" : Jarvis propose tes sites (1, 2, 3...), tu dis le numero, il ouvre ----------
_attente_choix = {"options": None, "expire": 0.0, "action": None}
_NUM_MOTS = (("1", "un", "une", "premier", "premiere", "1er", "uns", "hun", "unne", "numero1", "choisin", "choisun", "choisein", "choisi1", "choix1"), ("2", "deux", "deuxieme", "second", "seconde", "deu", "d'eux", "2eme"),
             ("3", "trois", "troisieme", "troi", "troie", "3eme"), ("4", "quatre", "quatrieme", "catre", "cat", "4eme"), ("5", "cinq", "cinquieme", "sinq", "saint", "sink", "5eme"),
             ("6", "six", "sixieme", "cis", "6eme"), ("7", "sept", "septieme", "cet", "7eme"), ("8", "huit", "huitieme", "8eme"))
_ALIAS_CHOIX = {"lozpad": ("lospad", "ospad", "lauspad", "lospade", "lozpade", "losspad", "lozepad", "lozpat", "lospat", "lospas", "lespade", "lespad", "spade", "spad", "lozpass", "lozpas", "lospass", "lozpade", "lopad", "lauzpad", "lozbad", "lospab"),
                "hbo": ("hb", "abo", "hbomax", "achbeo", "ashbeo", "hbeau", "hbomaxx", "achebeo", "achebo", "ashbo", "hbau", "hbot", "ashebo", "achbo")}


def _choix_streaming():
    """Sites de reglages_assistant.json : "streaming_choix": [["Netflix", "https://..."], ["Disney+", "https://..."]]"""
    import json
    res = []
    try:
        with open(os.path.join(os.path.dirname(LOG_FILE), "reglages_assistant.json"), encoding="utf-8") as f:
            for it in (json.load(f).get("streaming_choix") or []):
                if isinstance(it, (list, tuple)) and len(it) == 2 and str(it[1]).strip():
                    res.append((str(it[0]).strip(), str(it[1]).strip()))
    except Exception:
        pass
    return res


def _proposer_streaming():
    opts = _choix_streaming()
    if not opts:
        return False
    if len(opts) == 1:
        parler("J'ouvre %s, Virus." % opts[0][0])
        _ouvrir_lien_choisi(opts[0])
        return True
    _attente_choix["options"] = opts
    _attente_choix["action"] = _ouvrir_lien_choisi
    _attente_choix["expire"] = time.time() + 60
    parler("Voici tes choix, Virus. " + " ".join("%d, %s." % (i + 1, n) for i, (n, _) in enumerate(opts)) + " Dis-moi le numéro.")
    return True



def _choix_playlists():
    """"musique_choix": [["Rock", "https://..."], ["Calme", "https://..."]] dans reglages_assistant.json"""
    import json
    res = []
    try:
        with open(os.path.join(os.path.dirname(LOG_FILE), "reglages_assistant.json"), encoding="utf-8") as f:
            for it in (json.load(f).get("musique_choix") or []):
                if isinstance(it, (list, tuple)) and len(it) == 2 and str(it[1]).strip():
                    res.append((str(it[0]).strip(), str(it[1]).strip()))
    except Exception:
        pass
    return res


def _lancer_playlist_choisie(opt):
    _playlist_choisie["url"] = opt[1]
    try:
        _lancer_playlist_discret()
    except Exception:
        log("Playlist choisie : echec", traceback.format_exc())
        parler("Je n'ai pas réussi à lancer %s, Virus." % opt[0])
    finally:
        time.sleep(3)
        _playlist_choisie["url"] = None


def _proposer_playlists():
    opts = _choix_playlists()
    if not opts:
        return False
    if len(opts) == 1:
        parler("Je lance %s, Virus." % opts[0][0])
        threading.Thread(target=_lancer_playlist_choisie, args=(opts[0],), daemon=True).start()
        return True
    _attente_choix["options"] = opts
    _attente_choix["action"] = lambda o: threading.Thread(target=_lancer_playlist_choisie, args=(o,), daemon=True).start()
    _attente_choix["expire"] = time.time() + 60
    if all(re.fullmatch(r"playlist\s*%d" % (i + 1), n.strip(), re.I) for i, (n, _) in enumerate(opts)):
        nums = [str(i + 1) for i in range(len(opts))]
        parler("Quelle playlist, Virus ? Playlist " + ", ".join(nums[:-1]) + " ou " + nums[-1] + " ?")
    else:
        parler("Quelle playlist, Virus ? " + " ".join("%d, %s." % (i + 1, n) for i, (n, _) in enumerate(opts)) + " Dis-moi le numéro.")
    return True



# ---------- FILMS : lire les titres a l'ecran et cliquer (image, puis lecteur) ----------
_films = {"t": 0.0, "lignes": [], "f11": False, "tous": [], "t_tous": 0.0}

_FICHIER_ETAT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "etat_streaming.json")
_fenetre_streaming = {"hwnd": None, "nom": None}


def _site_streaming_ouvert():
    """Verifie VRAIMENT : une fenetre visible dont le titre porte le nom d'un de tes sites (Lozpad, HBO...). Sinon None."""
    u = ctypes.windll.user32
    noms = {"lozpad", "hbo"}
    for n, _u in _choix_streaming():
        nn = _sans_accents(n).lower().strip()
        if len(nn) >= 3:
            noms.add(nn)
    trouve = []

    def cb(h, _):
        try:
            if u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0:
                t = _sans_accents(_titre_fenetre(h)).lower()
                if any(n in t for n in noms):
                    trouve.append((h, t))
        except Exception:
            pass
        return True
    P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    try:
        u.EnumWindows(P(cb), 0)
    except Exception:
        pass
    log("Streaming : controle des fenetres ->", [t for _h, t in trouve] or "aucun site ouvert")
    return trouve[0][0] if trouve else None


def _sauver_etat():
    """Garde la fenetre du site et le plein ecran, pour que Jarvis s'en souvienne apres un redemarrage."""
    import json
    try:
        with open(_FICHIER_ETAT, "w", encoding="utf-8") as f:
            json.dump({"hwnd": _fenetre_streaming.get("hwnd"), "nom": _fenetre_streaming.get("nom"),
                       "f11": bool(_films.get("f11")),
                       "tous": list(_films.get("tous") or []), "t_tous": _films.get("t_tous", 0.0)}, f)
    except Exception:
        pass


def _charger_etat():
    import json
    try:
        with open(_FICHIER_ETAT, encoding="utf-8") as f:
            d = json.load(f)
        h = d.get("hwnd")
        if h and ctypes.windll.user32.IsWindow(h) and ctypes.windll.user32.IsWindowVisible(h) \
                and _sans_accents(str(d.get("nom") or "x")).lower()[:4] in _sans_accents(_titre_fenetre(h)).lower():
            _fenetre_streaming["hwnd"], _fenetre_streaming["nom"] = h, d.get("nom")
            _films["f11"] = bool(d.get("f11"))
            if d.get("tous") and time.time() - float(d.get("t_tous") or 0) < 6 * 3600:
                _films["tous"], _films["t_tous"] = list(d["tous"]), float(d.get("t_tous") or 0)
                _films["t"] = time.time()
                log("Streaming : %d titres retrouves en memoire apres redemarrage" % len(_films["tous"]))
            log("Streaming : fenetre retrouvee apres redemarrage :", _fenetre_streaming["nom"])
    except Exception:
        pass
_UI_EXACT = {"accueil", "rechercher", "recherche", "films", "film", "series", "serie", "connexion", "menu", "parametres", "mentions legales",
             "contact", "aide", "profil", "nouveau", "nouveaute", "nouveautes", "populaires", "tendances", "genres", "categories",
             "regarder", "lecture", "ajouter", "cookies", "accepter", "details", "evaluer", "top 10", "top10", "original", "hbo", "max", "hbo max",
             "recent", "animation", "documentaire", "spectacle", "sagas", "acteurs", "catalogue", "tendances", "derniers ajouts", "top 15", "synopsis", "lozpad", "haut", "plus tot", "bas", "suivant", "precedent"}
_UI_PHRASES = ("toutes les sagas", "tous les acteurs", "tous les films", "toutes les series", "reprendre la lecture", "recommande pour vous", "a l'affiche", "nouvel episode", "http", "www.", "©", "se connecter", "s'inscrire",
               "voir tout", "voir plus", "ma liste", "mon compte", "regarder maintenant", "vous aimerez", "ajoutes recemment", "original",
               "pensez a partager", "trouvez votre film", "eteindre la lumiere", "derniers ajouts", "top 15", "nouveaux films", "films en tendance", "plus tot")


def _titre_fenetre(h):
    u = ctypes.windll.user32
    n = u.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 2)
    u.GetWindowTextW(h, b, n + 1)
    return b.value


_charger_etat()      # apres _titre_fenetre : il en a besoin


def _fenetre_films():
    """Fenetre du site de films : par le nom du site dans son titre, sinon celle ouverte par 'streaming'."""
    u = ctypes.windll.user32
    trouve = []

    def cb(h, _):
        try:
            if u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0:
                t = _titre_fenetre(h).lower()
                if "lozpad" in t or "hbo" in t:
                    trouve.append(h)
        except Exception:
            pass
        return True
    P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    u.EnumWindows(P(cb), 0)
    if trouve:
        return trouve[0]
    h = _fenetre_streaming["hwnd"]
    if h and u.IsWindow(h) and u.IsWindowVisible(h):
        return h
    return None


def _devant(h):
    u = ctypes.windll.user32
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    u.ShowWindow(h, 3)
    u.SetForegroundWindow(h)
    time.sleep(0.6)


def _capture_fenetre(h):
    from PIL import ImageGrab
    class R(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    r = R()
    ctypes.windll.user32.GetWindowRect(h, ctypes.byref(r))
    img = ImageGrab.grab(bbox=(r.l, r.t, r.r, r.b), all_screens=True)
    return img, r.l, r.t


def _ocr_image(img):
    """Lit le texte d'une image avec l'OCR de Windows. Renvoie [(texte, x, y, largeur, hauteur)] (coordonnees de l'image)."""
    cache = getattr(img, "_jarvis_ocr", None)
    if cache is not None:
        return list(cache)           # cette image a deja ete lue : pas besoin de recommencer
    tmp = os.path.join(os.environ.get("TEMP", "."), "jarvis_films_%s.png" % uuid.uuid4().hex[:8])      # un fichier par lecture : plusieurs lectures en meme temps
    from PIL import Image
    img_orig = img
    img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)      # le petit texte est mieux lu en grand
    img.save(tmp)
    ps = """
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime]
    function Await($op, $type) {
        $m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod } | Select-Object -First 1
        $t = $m.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(); return $t.Result
    }
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('%s')) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    $res = Await ($ocr.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    foreach ($line in $res.Lines) {
        $x1 = 99999; $y1 = 99999; $x2 = 0; $y2 = 0
        foreach ($w in $line.Words) {
            $r = $w.BoundingRect
            if ($r.X -lt $x1) { $x1 = $r.X }; if ($r.Y -lt $y1) { $y1 = $r.Y }
            if (($r.X + $r.Width) -gt $x2) { $x2 = $r.X + $r.Width }; if (($r.Y + $r.Height) -gt $y2) { $y2 = $r.Y + $r.Height }
        }
        Write-Output ("{0}|{1}|{2}|{3}|{4}" -f [int]$x1, [int]$y1, [int]($x2 - $x1), [int]($y2 - $y1), $line.Text)
    }
    """ % tmp.replace("'", "''")
    res = []
    try:
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000, timeout=40).decode("utf-8", errors="ignore")
        for l in out.splitlines():
            p = l.strip().split("|", 4)
            if len(p) == 5:
                try:
                    res.append((p[4].strip(), int(p[0]) // 2, int(p[1]) // 2, int(p[2]) // 2, int(p[3]) // 2))
                except ValueError:
                    pass
    except Exception:
        log("OCR films : echec", traceback.format_exc())
    _suppr(tmp)
    try:
        img_orig._jarvis_ocr = list(res)
    except Exception:
        pass
    return res


def _est_un_titre(t):
    tl = _sans_accents(t).strip()
    if not (3 <= len(tl) <= 45):
        return False
    if sum(c.isalpha() for c in tl) < 0.6 * len(tl):
        return False
    if tl in _UI_EXACT or any(m in tl for m in _UI_PHRASES) or re.match(r"^\d{4}\b", tl):
        return False
    return True


def _changement(img1, img2):
    from PIL import ImageChops, ImageStat
    a = img1.resize((160, 90)).convert("L")
    b = img2.resize((160, 90)).convert("L")
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]


def _fenetre_films_prete():
    h = _fenetre_films()
    if not h:
        parler("Je ne trouve pas la fenêtre du site de films, Virus. Ouvre-la avec « streaming » et redis-moi.")
        return None
    _devant(h)
    return h


def _lignes_titres(img, l, t, tout=False):
    """Titres de films : d'abord les legendes sous les affiches (petit texte gras), sinon les grands titres ecrits sur les affiches."""
    haut_min = max(11, int(img.height * 0.011))
    haut_big = max(22, int(img.height * 0.021))
    toutes = [(tx, x, y, w, hh) for tx, x, y, w, hh in _ocr_image(img) if y >= 200 and hh >= haut_min]
    petites = sorted((a for a in toutes if a[4] < haut_big), key=lambda a: (a[2], a[1]))
    grandes = [a for a in toutes if a[4] >= haut_big]
    # une legende sur deux lignes ("Comment braquer une" / "banque") : on recolle la ligne du dessous
    fusion = []
    for a in petites:
        for k, f in enumerate(fusion):
            if abs(a[1] - f[1]) <= 14 and 0 < a[2] - (f[2] + f[4] - 0) <= max(8, int(f[4] * 0.9)) and not a[0][:1].isdigit() and not f[0][:1].isdigit():
                fusion[k] = (f[0] + " " + a[0], f[1], f[2], max(f[3], a[3]), a[2] + a[4] - f[2])
                break
        else:
            fusion.append(a)
    def _est_un_acteur(tx):
        if " dans " not in tx:
            return False
        avant = tx.split(" dans ")[0].split()
        return 1 <= len(avant) <= 4 and all(m[:1].isupper() or m[:1] in ".-'" for m in avant)
    fusion = [a for a in fusion if not _est_un_acteur(a[0])]
    legendes = [a for a in fusion if _est_un_titre(a[0])]
    # un vrai film a dessous une ligne "2026 Comedie" ; un acteur a dessous "dans <film>" -> on ne garde que les films
    brut = [b for b in _ocr_image(img) if b[2] >= 200] if len(legendes) >= 3 else []
    def _ligne_dessous(a):
        for b in brut:
            if abs(b[1] - a[1]) <= 24 and 0 < b[2] - (a[2] + a[4]) <= max(26, int(a[4] * 2.2)):
                return b[0].strip().lower()
        return ""
    if legendes:
        avec_annee = [a for a in legendes if re.match(r"^(19|20)\d\d\b", _ligne_dessous(a))]
        if len(avec_annee) >= 3:
            legendes = avec_annee
        else:
            legendes = [a for a in legendes if not _ligne_dessous(a).startswith("dans ")]
    if tout:      # scan de la page entiere : on garde aussi les titres ecrits en grand sur les affiches (sagas...)
        choisies = legendes + [a for a in grandes if _est_un_titre(a[0])]
    else:
        choisies = legendes if len(legendes) >= 3 else [a for a in (grandes + fusion) if _est_un_titre(a[0])]
    choisies.sort(key=lambda a: (round(a[2] / 90), a[1]))
    return [(tx, x + l, y + t, w, hh) for tx, x, y, w, hh in choisies]


def _scanner_titres(h, essais=4):
    """Lit les titres de la fenetre ; si la page est encore sur la grande image du haut, la fait defiler vers le bas."""
    import pyautogui
    pyautogui.FAILSAFE = False
    titres = []
    for k in range(essais):
        img, l, t = _capture_fenetre(h)
        lignes = _lignes_titres(img, l, t)
        vus, titres = set(), []
        for lg in lignes:
            kk = _norm_nom(lg[0])
            if kk not in vus:
                vus.add(kk)
                titres.append(lg)
        if len(titres) >= 3 or k == essais - 1:
            break
        with _verrou_actions:
            pyautogui.moveTo(l + img.width // 2, t + img.height // 2, duration=0.15)
            pyautogui.scroll(-700)
        time.sleep(1.0)
    return titres


def _remonter_en_haut(h, pyautogui):
    """Remonte la page jusqu'en haut et verifie que l'ecran ne bouge plus (un seul grand coup de molette ne suffit pas sur une page longue)."""
    prec = None
    for _ in range(40):
        pyautogui.scroll(1500)
        time.sleep(0.25)
        img, _l, _t = _capture_fenetre(h)
        if prec is not None and _changement(prec, img) < 0.5:
            return True
        prec = img
    return False


def _scan_page_complete(h):
    """Fait defiler la page du haut vers le bas, lit les titres a chaque ecran et les garde TOUS en memoire (sans rien dire). Revient en haut."""
    import pyautogui
    pyautogui.FAILSAFE = False
    _scan_pause["jusqua"] = time.time() + 120
    noms, vus, prec = [], set(), None
    try:
        _devant(h)
        with _verrou_actions:
            img, l, t = _capture_fenetre(h)
            pyautogui.moveTo(l + img.width // 2, t + img.height // 2, duration=0.15)
            t_debut = time.time()
            _remonter_en_haut(h, pyautogui)
            time.sleep(0.5)
            from concurrent.futures import ThreadPoolExecutor
            ex = ThreadPoolExecutor(max_workers=4)       # la lecture de l'ecran se fait pendant que la page defile
            taches = []
            for k in range(22):
                img, l, t = _capture_fenetre(h)
                if prec is not None and _changement(prec, img) < 0.8:
                    break                         # la page ne bouge plus : on est en bas
                prec = img
                taches.append(ex.submit(_lignes_titres, img, l, t, True))
                pyautogui.scroll(-600)       # un pas plus petit qu'un ecran : on ne saute aucune ligne
                time.sleep(0.55)
            for f in taches:
                try:
                    for lg in f.result(timeout=60):
                        kk = _norm_nom(lg[0])
                        if kk and kk not in vus:
                            vus.add(kk)
                            noms.append(lg[0])
                except Exception:
                    log("Films : lecture d'un ecran impossible", traceback.format_exc())
            ex.shutdown(wait=False)
            log("Films : %d ecrans lus en %.0f s" % (len(taches), time.time() - t_debut))
            _remonter_en_haut(h, pyautogui)
            time.sleep(0.4)
    except Exception:
        log("Films : scan de la page complete impossible", traceback.format_exc())
    _films["tous"], _films["t_tous"] = noms, time.time()
    _films["t"] = time.time()
    _sauver_etat()
    log("Films : page complete scannee, %d titres gardes en memoire :" % len(noms), noms)
    _scan_pause["jusqua"] = time.time() + 3
    return noms


def _aller_au_titre(nom):
    """Utilise la recherche du navigateur (Ctrl+F) pour faire defiler la page jusqu'au titre, meme s'il est loin."""
    import pyautogui
    pyautogui.FAILSAFE = False
    try:
        import pyperclip
        pyperclip.copy(nom)
    except Exception:
        subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value '%s'" % nom.replace("'", "''")],
                       creationflags=0x08000000, timeout=10)
    with _verrou_actions:
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.5)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        pyautogui.press("enter")
        time.sleep(0.6)
        pyautogui.press("esc")          # ferme la barre de recherche, la page reste a l'endroit trouve
        time.sleep(0.9)


def _dire_titres(titres, a_voix_haute=True):
    log("Films : titres lus :", [t_[0] for t_ in titres])
    _films["t"], _films["lignes"] = time.time(), titres
    if not titres:
        parler("Je ne lis aucun titre sur cette page, Virus.")
        return
    if not a_voix_haute:
        return          # lecture en silence : les titres sont gardes en memoire, tu n'entends rien
    parler("Je lis %d titres : %s. Dis-moi lequel lancer, ou dis « descends »." % (len(titres), ", ".join(t_[0] for t_ in titres[:12])))


def _lire_les_films():
    h = _fenetre_films_prete()
    if not h:
        return True
    _dire_titres(_scanner_titres(h))
    return True


def _defiler_films(dem):
    """'descends' / 'remonte' : fait defiler la page du site de films puis relit les titres."""
    if time.time() - _films["t"] > 900:
        return False
    h = _fenetre_films_prete()
    if not h:
        return True
    import pyautogui
    pyautogui.FAILSAFE = False
    img, l, t = _capture_fenetre(h)
    bas = not _contient(dem, "remonte", "monte", "haut")
    with _verrou_actions:
        pyautogui.moveTo(l + img.width // 2, t + img.height // 2, duration=0.15)
        pyautogui.scroll(-800 if bas else 800)
    time.sleep(1.2)
    _dire_titres(_scanner_titres(h, essais=1), a_voix_haute=False)
    return True


_scan_pause = {"jusqua": 0.0}


def _surveiller_films():
    """Quand la page du site de films change (defilement, nouvelle page), relit les titres EN SILENCE et les garde en memoire."""
    from PIL import ImageChops
    derniere, a_relire = None, False
    while True:
        time.sleep(1.5)
        try:
            if _silence["actif"] or time.time() < _scan_pause["jusqua"] or _verrou_actions.locked():
                derniere = None
                continue
            h = _fenetre_films()
            if not h or ctypes.windll.user32.GetForegroundWindow() != h or ctypes.windll.user32.IsIconic(h):
                derniere = None
                continue
            img, l, t = _capture_fenetre(h)
            if derniere is not None:
                d = _changement(derniere, img)
                if d > 1.5:
                    a_relire = True           # la page bouge : on attend qu'elle se stabilise
                elif a_relire:
                    a_relire = False          # page stable apres un mouvement : on relit
                    lignes = _lignes_titres(img, l, t)
                    vus, tt = set(), []
                    for lg in lignes:
                        kk = _norm_nom(lg[0])
                        if kk not in vus:
                            vus.add(kk)
                            tt.append(lg)
                    if tt:
                        _films["t"], _films["lignes"] = time.time(), tt
                        _exist = {_norm_nom(x) for x in (_films.get("tous") or [])}
                        for _x in tt:
                            if _norm_nom(_x[0]) not in _exist:
                                _films.setdefault("tous", []).append(_x[0])
                                _exist.add(_norm_nom(_x[0]))
                        _films["t_tous"] = time.time()
                        log("Films : page changee, titres relus en silence :", [x[0] for x in tt])
            derniere = img
        except Exception:
            derniere = None


def _mode_silence_film():
    """Le film tourne : Jarvis se tait (il n'ecoute plus que le mot de reveil) jusqu'a ce que tu dises "Jarvis"."""
    global ecoute_libre_jusqua
    time.sleep(0.5)
    ecoute_libre_jusqua = 0.0
    _silence["actif"] = True
    log("Silence : active (film en cours)")


def _lignes_journal_recentes(minutes):
    """Lit la fin du fichier journal (il survit aux redemarrages) : liste de lignes sans l'heure, des dernieres minutes."""
    try:
        with open(LOG_FILE, "rb") as f:
            f.seek(0, 2)
            taille = f.tell()
            f.seek(max(0, taille - 600000))
            brut = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []
    maintenant = datetime.datetime.now()
    limite = maintenant - datetime.timedelta(minutes=minutes)
    res, jour, precedent = [], maintenant.date(), None
    for ligne in reversed(brut):
        m = re.match(r"(\d\d):(\d\d):(\d\d) (.*)", ligne)
        if not m:
            continue
        h = datetime.time(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if precedent is None:
            if datetime.datetime.combine(jour, h) > maintenant + datetime.timedelta(minutes=2):
                jour -= datetime.timedelta(days=1)   # la derniere ligne date d'hier soir
        elif h > precedent:
            jour -= datetime.timedelta(days=1)       # on a passe minuit en remontant
        precedent = h
        if datetime.datetime.combine(jour, h) < limite:
            break
        res.append(m.group(4))
    res.reverse()
    return res


def _resume_recent(minutes=60):
    """Resume parle de ce qui s'est passe ces dernieres minutes : ce que Virus a demande, les alertes, les problemes."""
    demandes, problemes, dls = [], [], 0
    for ligne in _lignes_journal_recentes(minutes):
        if ligne.startswith("Entendu :") and "parasite" not in ligne and "boucle ignoree" not in ligne:
            x = ligne[len("Entendu :"):].strip()
            if x:
                demandes.append(x)
        elif re.match(r"(?:Erreur|ERREUR)\b", ligne) or "impossible" in ligne.lower():
            problemes.append(re.split(r"\s*:", ligne, 1)[0].strip())
        elif ligne.startswith("Telechargement fini :"):
            dls += 1
    if demandes:
        demandes = demandes[:-1]          # la derniere, c'est "que s'est-il passe" elle-meme
    phrases = []
    if demandes:
        phrases.append("Ces %d dernières minutes, tu m'as demandé %d chose%s. La dernière était : %s." % (
            minutes, len(demandes), "s" if len(demandes) > 1 else "", demandes[-1].rstrip(".?! ")))
    else:
        phrases.append("Je n'ai rien reçu de toi ces %d dernières minutes, Virus." % minutes)
    if dls:
        phrases.append("%d téléchargement%s terminé%s." % (dls, "s" if dls > 1 else "", "s" if dls > 1 else ""))
    if problemes:
        uniques = list(dict.fromkeys(problemes))[:2]
        phrases.append("J'ai eu %d problème%s : %s." % (len(problemes), "s" if len(problemes) > 1 else "", ", ".join(uniques)))
    else:
        phrases.append("Aucun problème.")
    return phrases


def _mode_sommeil():
    """Sommeil demande : meme principe que le silence du film (il n'ecoute plus que le mot de reveil)."""
    global ecoute_libre_jusqua
    time.sleep(6.0)          # le temps de finir la phrase d'adieu
    ecoute_libre_jusqua = 0.0
    _silence["sommeil"] = True
    _silence["actif"] = True
    log("Silence : active (sommeil demande)")


def _retour_accueil_films():
    """'retour a l'accueil' : sort du plein ecran, rouvre la page d'accueil du meme site (meme fenetre) et lit les films."""
    h = _fenetre_films()
    if not h:
        # pendant un film le titre de la fenetre peut ne plus porter le nom du site : on prend la fenetre devant si c'est un navigateur
        fg = ctypes.windll.user32.GetForegroundWindow()
        if fg and re.search(r"(chrome|firefox|edge|brave|opera)", _titre_fenetre(fg).lower()):
            h = fg
    if not h:
        return False
    _scan_pause["jusqua"] = time.time() + 40
    titre = _titre_fenetre(h).lower()
    url = None
    for nom, u in _choix_streaming():
        if (_fenetre_streaming.get("nom") == nom and _fenetre_streaming.get("hwnd") == h) or _norm_nom(nom)[:4] in _norm_nom(titre) or ("hbo" in titre and "hbo" in nom.lower()) or ("lozpad" in titre and "lozpad" in nom.lower()):
            url = u
            break
    if not url and _fenetre_streaming.get("nom"):
        for nom, u in _choix_streaming():
            if nom == _fenetre_streaming["nom"]:
                url = u
    if not url and len(_choix_streaming()) == 1:
        url = _choix_streaming()[0][1]
    if not url:
        parler("Je ne sais pas quelle est la page d'accueil de ce site, Virus.")
        return True
    import pyautogui
    pyautogui.FAILSAFE = False
    _devant(h)
    with _verrou_actions:
        if _films.get("f11"):
            pyautogui.press("f11")
            _films["f11"] = False
            _sauver_etat()
        else:
            pyautogui.press("esc")
        time.sleep(1.2)
        avant, _, _ = _capture_fenetre(h)
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.4)
        try:        # coller l'adresse (le clavier AZERTY abimait les ":" quand on la tapait touche par touche)
            import pyperclip
            pyperclip.copy(url)
        except Exception:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value '%s'" % url.replace("'", "''")],
                           creationflags=0x08000000, timeout=10)
        time.sleep(0.2)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        pyautogui.press("enter")
    time.sleep(5)
    apres, _, _ = _capture_fenetre(h)
    if _changement(avant, apres) < 3:
        parler("Je n'ai pas réussi à revenir à l'accueil, Virus. La page n'a pas changé.")
        return True
    # on relit les titres en silence (pour garder leur position a jour), sans les redire
    t_ = _scanner_titres(h)
    if t_:
        _films["t"], _films["lignes"] = time.time(), t_
    n_ = _scan_page_complete(h)
    parler("Je suis revenu à l'accueil, Virus. J'ai %d titres en mémoire, dis-moi lequel lancer." % max(len(n_), len(t_)))
    return True


def _ecarter_souris(h):
    """Pendant le film : la souris quitte le lecteur (sinon la petite bulle noire « Lecteur… » reste affichee au milieu de l'ecran).
    Elle va sur un autre ecran s'il y en a un a cote du film, sinon dans un coin de l'ecran du film."""
    try:
        import pyautogui
        pyautogui.FAILSAFE = False
        u = ctypes.windll.user32
        class R(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
        r = R()
        u.GetWindowRect(h, ctypes.byref(r))
        vx, vy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        vw, vh = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        cy = min(max((r.t + r.b) // 2, vy + 20), vy + vh - 20)
        if vx + vw - r.r > 120:            # de la place a droite du film : un autre ecran
            cible = (r.r + 80, cy)
        elif r.l - vx > 120:               # ou a gauche
            cible = (r.l - 80, cy)
        else:                              # un seul ecran : coin en bas a droite
            cible = (r.r - 6, r.b - 6)
        with _verrou_actions:
            pyautogui.moveTo(cible[0], cible[1], duration=0.3)
        log("Films : souris ecartee du lecteur vers", cible)
    except Exception:
        log("Films : souris non ecartee", traceback.format_exc())


def _chercher_par_recherche(h, titre, score):
    """Lozpad : utilise la barre de recherche du site (au lieu de lire toute la grille). Renvoie (img, l, t, score, texte, x, y, w, h) ou None."""
    import pyautogui
    pyautogui.FAILSAFE = False
    if len(_norm_nom(titre)) < 3:
        return None
    try:
        champ = None
        for essai in range(2):
            img, l, t = _capture_fenetre(h)
            for a in _ocr_image(img):
                n = _norm_nom(a[0])
                if "trouvezvotrefilm" in n or "votrefilmunesaga" in n or "unesagaunacteur" in n:
                    champ = a
                    break
            if champ or essai == 1:
                break
            # la barre n'est pas visible : on revient a l'accueil du site (adresse prise dans reglages_assistant.json)
            accueil = next((u for n_, u in _choix_streaming() if "lozpad" in n_.lower()), None)
            if not accueil:
                break
            _copier_texte(accueil)
            with _verrou_actions:
                pyautogui.hotkey("ctrl", "l")
                time.sleep(0.2)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.2)
                pyautogui.press("enter")
            time.sleep(3.5)
        if not champ:
            log("Films : barre de recherche Lozpad introuvable, je lis la grille comme avant")
            return None
        cx, cy = l + champ[1] + champ[3] // 2, t + champ[2] + champ[4] // 2
        _copier_texte(titre)
        with _verrou_actions:
            pyautogui.moveTo(cx, cy, duration=0.2)
            pyautogui.click()
            time.sleep(0.3)
            pyautogui.hotkey("ctrl", "a")
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.4)
            pyautogui.press("enter")
        log("Films : recherche Lozpad de '%s'" % titre)
        meilleur = None
        for _essai in range(4):
            time.sleep(1.6)
            img, l, t = _capture_fenetre(h)
            brut = [(a[0], a[1] + l, a[2] + t, a[3], a[4]) for a in _ocr_image(img) if len(a[0].strip()) >= 3]
            # le texte tape dans la barre ne doit pas compter comme un resultat : on ne garde que ce qui est SOUS la barre
            q = _norm_nom(titre)
            plancher = cy + 50
            for a in brut:
                if _norm_nom(a[0]) == q and a[2] < t + img.height * 0.4:
                    plancher = max(plancher, a[2] + a[4] + 30)
                    break
            cands = [a for a in brut if a[2] > plancher]
            for a in list(cands):          # titre sur deux lignes
                for b in list(cands):
                    if abs(a[1] - b[1]) <= 30 and 0 < b[2] - (a[2] + a[4]) <= max(10, a[4]):
                        cands.append((a[0] + " " + b[0], a[1], a[2], max(a[3], b[3]), b[2] + b[4] - a[2]))
            if cands:
                sc, tx, x, y, w, hh = max(((score(a[0]), *a) for a in cands), key=lambda z: z[0])
                log("Films : meilleur resultat de recherche '%s' (score %.2f)" % (tx, sc))
                meilleur = (img, l, t, sc, tx, x, y, w, hh)
                if sc >= 0.75:
                    return meilleur
        return meilleur if meilleur and meilleur[3] >= 0.6 else None
    except Exception:
        log("Films : recherche Lozpad impossible", traceback.format_exc())
        return None


def _copier_texte(texte):
    try:
        import pyperclip
        pyperclip.copy(texte)
    except Exception:
        subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value '%s'" % texte.replace("'", "''")],
                       creationflags=0x08000000, timeout=10)


def _lancer_film(dem):
    """'lance <titre>' : un clic sur le film, puis un clic sur le lecteur. Seulement si le titre est bien sur la page."""
    import difflib
    frais = time.time() - _films["t"] <= 900 and bool(_films["lignes"])
    explicite = bool(re.search(r"\b(clique sur|clic sur|le film|la série|la serie)\b", dem))
    if not frais and not (explicite and _fenetre_films()):
        return False
    _scan_pause["jusqua"] = time.time() + 90
    d = re.sub(r"^.*?\b(?:lance|lancer|mets|met|regarde|regarder|joue|ouvre|ouvrir|clique sur|clic sur|clique)\b\s*", "", dem)
    d = re.sub(r"\b(?:le film|la série|la serie|le|la|les|un|une|moi|s'il te plaît|s'il te plait)\b", " ", d)
    cible = _norm_nom(re.sub(r"[,;.!?\-]+", " ", d))
    if len(cible) < 3 or cible in ("bouton", "lebouton", "ici", "lecture", "lecteur", "play", "ca", "cela", "celui", "celuici", "celuila"):
        return False
    def score(tx):
        n = _norm_nom(tx)
        if not n:
            return 0.0
        if n == cible:
            return 1.0
        full = difflib.SequenceMatcher(None, cible, n).ratio()
        if len(n) > len(cible) >= 4:
            # titre long avec un sous-titre (« Spider-Man : No Way Home - Version longue ») : on compare ce que tu dis au DEBUT et a chaque morceau du titre,
            # ce qui tolere aussi une erreur d'ecoute (« No Why Home »)
            L = len(cible)
            part = max(difflib.SequenceMatcher(None, cible, n[k:k + L]).ratio() for k in range(0, len(n) - L + 1))
            return max(full, part * 0.95)
        if len(n) >= 4 and n in cible:
            return max(full, 0.5 + 0.45 * len(n) / len(cible))      # un titre plus court que ce que tu dis ne vaut pas le titre complet
        return full
    _tous = list(_films.get("tous") or [])
    _scan_ici = []
    if frais and not explicite and max([score(t_[0]) for t_ in _films["lignes"]] + [score(n_) for n_ in _tous]) < 0.6:
        return False
    h = _fenetre_films_prete()
    if not h:
        return True
    if "hbo" in _titre_fenetre(h).lower() or "max" in _titre_fenetre(h).lower():
        import pyautogui
        pyautogui.FAILSAFE = False
        titre_hbo = re.sub(r"\s+", " ", d).strip()
        img_h, l_h, t_h = _capture_fenetre(h)
        try:
            import pyperclip
            pyperclip.copy(titre_hbo)
        except Exception:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value '%s'" % titre_hbo.replace("'", "''")], creationflags=0x08000000, timeout=10)
        with _verrou_actions:
            # Aller sur la page /search de HBO Max (donne le focus automatique au champ de recherche global)
            try:
                import pyperclip as _pc
                _pc.copy("https://www.hbomax.com/search")
            except Exception:
                subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value 'https://www.hbomax.com/search'"], creationflags=0x08000000, timeout=10)
            pyautogui.click(l_h + img_h.width // 2, t_h + 55)
            time.sleep(0.15)
            pyautogui.hotkey("ctrl", "l")
            time.sleep(0.2)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.15)
            pyautogui.press("enter")
            time.sleep(2.2)
            try:
                import pyperclip as _pc
                _pc.copy(titre_hbo)
            except Exception:
                subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value '%s'" % titre_hbo.replace("'", "''")], creationflags=0x08000000, timeout=10)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.2)
            pyautogui.press("enter")
        time.sleep(2.4)
        # Cliquer sur le 1er resultat affiche en haut a gauche de la grille de recherche HBO
        with _verrou_actions:
            pyautogui.click(l_h + int(img_h.width * 0.22), t_h + int(img_h.height * 0.42))
        time.sleep(2.5)
        img_p, l_p, t_p = _capture_fenetre(h)
        btns = [(a[0], a[1] + l_p, a[2] + t_p, a[3], a[4]) for a in _ocr_image(img_p) if re.match(r"^(regarder|lecture|lire|reprendre|commencer|play|watch)\b", _sans_accents(a[0]))]
        if btns:
            _, bx, by, bw, bh = btns[0]
            with _verrou_actions:
                pyautogui.click(bx + bw // 2, by + bh // 2)
                time.sleep(2.0)
        with _verrou_actions:
            pyautogui.press("f")
        parler("J'ai lancé %s sur HBO Max, Virus. Bon film !" % titre_hbo)
        _mode_silence_film()
        return True
    _rech = None
    if "lozpad" in _titre_fenetre(h).lower():
        _rech = _chercher_par_recherche(h, re.sub(r"\s+", " ", re.sub(r"[,;.!?\-]+", " ", d)).strip(), score)
    if _rech:
        img, l, t, sc, tx, x, y, w, hh = _rech
    else:
        img, l, t = _capture_fenetre(h)
        lignes = _lignes_titres(img, l, t)
        sc, tx, x, y, w, hh = max(((score(a[0]), *a) for a in lignes), key=lambda z: z[0]) if lignes else (0.0, "", 0, 0, 0, 0)
    if sc < 0.65 and not _tous:
        parler("Je mémorise la page, un instant, Virus.")
        _tous = _scan_page_complete(h)
        _scan_ici.append(1)
        img, l, t = _capture_fenetre(h)
        lignes = _lignes_titres(img, l, t)
        sc, tx, x, y, w, hh = max(((score(a[0]), *a) for a in lignes), key=lambda z: z[0]) if lignes else (0.0, "", 0, 0, 0, 0)
    if sc < 0.6:
        # le titre n'est pas dans la liste des films (sagas, affiches avec le nom dans l'image...) : on cherche le titre dit dans TOUT le texte visible a l'ecran
        try:
            brut = [(a[0], a[1] + l, a[2] + t, a[3], a[4]) for a in _ocr_image(img) if len(a[0].strip()) >= 3]
            cands = list(brut)
            for a in brut:        # titre sur deux lignes : on essaie aussi la ligne + celle du dessous
                for b in brut:
                    if abs(a[1] - b[1]) <= 30 and 0 < b[2] - (a[2] + a[4]) <= max(10, a[4]):
                        cands.append((a[0] + " " + b[0], a[1], a[2], max(a[3], b[3]), b[2] + b[4] - a[2]))
            if cands:
                sc2, tx2, x2, y2, w2, h2 = max(((score(a[0]), *a) for a in cands), key=lambda z: z[0])
                log("Films : recherche dans tout le texte de l'ecran : '%s' (score %.2f)" % (tx2, sc2))
                if sc2 >= 0.75:
                    sc, tx, x, y, w, hh = sc2, tx2, x2, y2, w2, h2
        except Exception:
            log("Films : recherche dans tout l'ecran impossible", traceback.format_exc())
    if sc < 0.65:
        import pyautogui
        pyautogui.FAILSAFE = False
        _prec_s = None
        for _pas_s in range(16):
            with _verrou_actions:
                pyautogui.moveTo(l + img.width // 2, t + img.height // 2, duration=0.1)
                pyautogui.scroll(-550)
            time.sleep(0.65)
            img, l, t = _capture_fenetre(h)
            if _prec_s is not None and _changement(_prec_s, img) < 0.8:
                break
            _prec_s = img
            lignes = _lignes_titres(img, l, t)
            if lignes:
                sc1, tx1, x1, y1, w1, hh1 = max(((score(a[0]), *a) for a in lignes), key=lambda z: z[0])
                if sc1 > sc:
                    sc, tx, x, y, w, hh = sc1, tx1, x1, y1, w1, hh1
            if sc < 0.65:
                brut = [(a[0], a[1] + l, a[2] + t, a[3], a[4]) for a in _ocr_image(img) if len(a[0].strip()) >= 3]
                if brut:
                    sc2, tx2, x2, y2, w2, h2 = max(((score(a[0]), *a) for a in brut), key=lambda z: z[0])
                    if sc2 > sc:
                        sc, tx, x, y, w, hh = sc2, tx2, x2, y2, w2, h2
            if sc >= 0.65:
                log("Films : '%s' repere en descendant (etape %d, score %.2f) -> arret !" % (tx, _pas_s + 1, sc))
                break
    deja_scanne = bool(_scan_ici)         # la page vient d'etre scannee dans cette commande ?
    for _tour in range(2):
        if sc >= 0.75:
            break
        if _tous:
            sc_m, nom_m = max(((score(n_), n_) for n_ in _tous), key=lambda z: z[0])
            log("Films : titre cherche dans la memoire de la page : '%s' (score %.2f)" % (nom_m, sc_m))
            if sc_m >= 0.6:
                _aller_au_titre(nom_m)
                img, l, t = _capture_fenetre(h)
                cands = [(a[0], a[1] + l, a[2] + t, a[3], a[4]) for a in _ocr_image(img) if len(a[0].strip()) >= 3]
                if cands:
                    sc3, tx3, x3, y3, w3, h3 = max(((score(a[0]), *a) for a in cands), key=lambda z: z[0])
                    log("Films : apres la recherche, '%s' vu a l'ecran (score %.2f)" % (tx3, sc3))
                    if sc3 >= 0.6:
                        sc, tx, x, y, w, hh = sc3, tx3, x3, y3, w3, h3
                        break
        if _tour == 0 and not deja_scanne:
            # titre introuvable dans la memoire : il y a peut-etre des nouveautes, on relit toute la page une fois
            log("Films : titre introuvable, je rescanne la page entiere")
            parler("Je ne le trouve pas, je relis la page, un instant.")
            _tous = _scan_page_complete(h)
            deja_scanne = True
            img, l, t = _capture_fenetre(h)
        else:
            break
    if sc < 0.6:
        parler("Je ne vois pas ce titre, Virus. Je ne clique pas.")
        return True
    titre_dit = re.sub(r"\s+", " ", re.sub(r"[,;.!?\-]+", " ", d)).strip()
    nom_film = tx if sc >= 0.9 else (titre_dit[:1].upper() + titre_dit[1:])      # le titre que tu as dit, pas une lecture bancale de l'ecran
    # le film est trouve : on demande avant de lancer
    if not _demander_oui_non("J'ai trouvé %s. Je le lance ?" % nom_film):
        parler("D'accord, je ne le lance pas, Virus.")
        return True
    import pyautogui
    pyautogui.FAILSAFE = False
    log("Films : clic 1 sur '%s' (score %.2f) en %d,%d" % (tx, sc, x + w // 2, y + hh // 2))
    with _verrou_actions:
        pyautogui.moveTo(x + w // 2, y + hh // 2, duration=0.2)
        pyautogui.click()
    time.sleep(3.5)
    img2, l2, t2 = _capture_fenetre(h)
    if _changement(img, img2) < 3:
        parler("J'ai cliqué sur %s, mais la page n'a pas changé, Virus." % nom_film)
        return True
    # le lecteur : sur Lozpad, le grand lecteur au milieu de la page ; ailleurs, le bouton lecture lu a l'ecran
    if "lozpad" in _titre_fenetre(h).lower():
        px, py, cible_l = l2 + img2.width // 2, t2 + int(img2.height * 0.48), "le lecteur"
    else:
        play = [(a_, b_, c_, d_, e_) for a_, b_, c_, d_, e_ in _ocr_image(img2)
                if re.match(r"^(lecture|lire|regarder|visionner|play|watch|reprendre|commencer)\b", _sans_accents(a_))]
        if play:
            a_, b_, c_, d_, e_ = play[0]
            px, py, cible_l = l2 + b_ + d_ // 2, t2 + c_ + e_ // 2, "le bouton « %s »" % a_
        else:
            px, py, cible_l = (l2 + img2.width // 2), (t2 + img2.height // 2), "le centre de la fenêtre"
    log("Films : clic 2 sur", cible_l, px, py)
    with _verrou_actions:
        pyautogui.moveTo(px, py, duration=0.2)
        pyautogui.click()
    time.sleep(4)
    img3, _, _ = _capture_fenetre(h)
    if _changement(img2, img3) < 1.5:
        parler("J'ai cliqué sur %s, puis sur %s, mais je ne vois pas de changement, Virus." % (nom_film, cible_l))
        return True
    # plein ecran du lecteur : touche F, puis on verifie que la barre du navigateur a disparu
    with _verrou_actions:
        pyautogui.press("f")
    time.sleep(2)
    img4, _, _ = _capture_fenetre(h)
    haut3 = img3.crop((0, 0, img3.width, min(140, img3.height)))
    haut4 = img4.crop((0, 0, img4.width, min(140, img4.height)))
    if _changement(haut3, haut4) > 8:
        log("Films : plein ecran obtenu")
        _ecarter_souris(h)
        parler("J'ai cliqué sur %s, puis sur %s. Le film est en plein écran, Virus. Bon film Virus, je reste dispo si tu as besoin." % (nom_film, cible_l))
        _mode_silence_film()
    else:
        log("Films : touche F sans effet, j'essaie F11")
        _films["f11"] = True
        _sauver_etat()
        with _verrou_actions:
            pyautogui.press("f11")
        time.sleep(2)
        img5, _, _ = _capture_fenetre(h)
        haut5 = img5.crop((0, 0, img5.width, min(140, img5.height)))
        if _changement(haut4, haut5) > 8:
            log("Films : plein ecran obtenu avec F11")
            _ecarter_souris(h)
            parler("J'ai cliqué sur %s, puis sur %s. Le film est en plein écran avec F11, Virus. Bon film Virus, je reste dispo si tu as besoin." % (nom_film, cible_l))
            _mode_silence_film()
        else:
            log("Films : plein ecran non obtenu")
            _ecarter_souris(h)
            parler("J'ai cliqué sur %s, puis sur %s. Le film se lance, mais je ne vois pas le plein écran, Virus. Bon film Virus, je reste dispo si tu as besoin." % (nom_film, cible_l))
            _mode_silence_film()
    return True


def _ouvrir_lien_choisi(opt):
    nom, url = opt
    try:
        os.startfile(url)
        def _retenir():
            time.sleep(5)
            h = ctypes.windll.user32.GetForegroundWindow()
            if h and _titre_fenetre(h):
                _fenetre_streaming["hwnd"] = h
                _fenetre_streaming["nom"] = nom
                _sauver_etat()
                time.sleep(6)
                try:
                    if _fenetre_films() == h and ctypes.windll.user32.GetForegroundWindow() == h:
                        _scan_page_complete(h)
                except Exception:
                    pass
        threading.Thread(target=_retenir, daemon=True).start()
    except Exception:
        log("Streaming : lien impossible a ouvrir :", url, traceback.format_exc())
        parler("Je n'ai pas réussi à ouvrir %s, Virus." % nom)


def _reponse_choix(clean):
    """True si la phrase repondait au menu 'streaming' (numero ou nom du site) ; ouvre alors le site choisi."""
    opts = _attente_choix["options"]
    if not opts:
        return False
    if time.time() > _attente_choix["expire"]:
        _attente_choix["options"] = None
        return False
    c = _sans_accents(clean)
    if re.search(r"\b(non|annule|laisse|stop|rien)\b", c):
        _attente_choix["options"] = None
        parler("D'accord Virus, je n'ouvre rien.")
        return True
    choix = None
    mots = set(re.findall(r"\w+", c))
    import difflib
    mots_l = re.findall(r"[\w']+", c)
    morceaux = {_norm_nom(" ".join(mots_l[k:k + m])) for m in (1, 2, 3) for k in range(len(mots_l))}
    morceaux.discard("")
    for i, (nom, _) in enumerate(opts):
        n = _norm_nom(nom)
        al = set(_ALIAS_CHOIX.get(n, ()))
        trouve = bool(n and len(n) >= 3 and n in _norm_nom(c)) or bool(al & morceaux)
        if not trouve and len(n) >= 5:       # nom ecrit de travers par la reconnaissance vocale ("l'ospad" pour "Lozpad")
            trouve = any(difflib.SequenceMatcher(None, n, m_).ratio() >= 0.7 for m_ in morceaux if len(m_) >= 4)
        if trouve or (i < len(_NUM_MOTS) and mots & set(_NUM_MOTS[i])):
            choix = i
            break
    if choix is None:
        # "Ah" tout seul : Whisper ecrit souvent ainsi un "un" dit vite. 1re fois on redemande, 2e fois de suite on prend le choix 1.
        if re.fullmatch(r"(ah|ha|a|eh|euh|oh)( (ah|ha|a|eh|euh|oh))*", c.strip(" .!?,;")):
            _attente_choix["ah"] = _attente_choix.get("ah", 0) + 1
            if _attente_choix["ah"] >= 2:
                log("Menu : 'Ah' repete, pris pour le choix 1")
                choix = 0
            else:
                log("Menu : 'Ah' seul, je redemande")
                parler("Je n'ai pas compris. Dis juste le nom : %s." % " ou ".join(o[0] for o in opts))
                return True
        else:
            return False
    _attente_choix["ah"] = 0
    _attente_choix["options"] = None
    nom, url = opts[choix]
    log("Menu : choix", choix + 1, nom)
    if _attente_choix.get("action") is _lire_ecran_choisi:
        parler("Je lis l'%s, Virus." % nom.lower())
    else:
        parler("J'ouvre %s, Virus." % nom if _attente_choix.get("action") is _ouvrir_lien_choisi else "Je lance %s, Virus." % nom)
    (_attente_choix.get("action") or _ouvrir_lien_choisi)((nom, url))
    return True


_derniere_playlist = 0.0


# ---------------------------------------------------------------------------
# S'ETEINDRE SOI-MEME / ETEINDRE LE PC (toujours avec confirmation ; le PC attend 30 s et on peut annuler)
# ---------------------------------------------------------------------------
_extinction_pc = {"jusqua": 0.0}


def _sans_acc(t):
    import unicodedata
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[,;.!?\-']+", " ", t)


_CODE_ENTREE = """
import ctypes, time, sys
time.sleep(2.5)
k = ctypes.windll.kernel32
k.FreeConsole()
if not k.AttachConsole(int(sys.argv[1])):
    sys.exit(0)
h = k.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)
class KEY(ctypes.Structure):
    _fields_ = [("bKeyDown", ctypes.c_int), ("wRepeatCount", ctypes.c_ushort), ("wVirtualKeyCode", ctypes.c_ushort),
                ("wVirtualScanCode", ctypes.c_ushort), ("uChar", ctypes.c_wchar), ("dwControlKeyState", ctypes.c_uint)]
class REC(ctypes.Structure):
    _fields_ = [("EventType", ctypes.c_ushort), ("pad", ctypes.c_ushort), ("Event", KEY)]
recs = (REC * 2)()
for i, bas in enumerate((1, 0)):
    recs[i].EventType = 1
    recs[i].Event.bKeyDown = bas
    recs[i].Event.wRepeatCount = 1
    recs[i].Event.wVirtualKeyCode = 13
    recs[i].Event.wVirtualScanCode = 28
    recs[i].Event.uChar = "\\r"
n = ctypes.c_uint(0)
k.WriteConsoleInputW(h, recs, 2, ctypes.byref(n))
"""


def _appuyer_entree_console():
    """Le lanceur attend "Appuyez sur une touche" apres l'arret. Un petit programme separe appuie sur Entree dans la fenetre de Jarvis
    quelques secondes apres sa fermeture (avant, la touche serait effacee par l'attente), pour que la fenetre se ferme seule."""
    try:
        subprocess.Popen([sys.executable, "-c", _CODE_ENTREE, str(os.getppid())], creationflags=0x00000008 | 0x00000200,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except Exception:
        pass


def _quitter_jarvis():
    """Dit au revoir, attend la fin de la phrase, ferme l'avatar puis ferme Jarvis."""
    log("Arret demande par la voix")
    parler("À bientôt, Virus.")
    t0 = time.time()
    time.sleep(1.0)
    while en_parole and time.time() - t0 < 12:
        time.sleep(0.3)
    time.sleep(0.8)
    try:
        _fermer_vieux_avatars()
    except Exception:
        pass
    _appuyer_entree_console()
    os._exit(0)


def _eteindre_pc_apres_accord():
    try:
        subprocess.run(["shutdown", "/s", "/t", "30", "/c", "Jarvis : extinction demandee"], creationflags=0x08000000, timeout=15)
        _extinction_pc["jusqua"] = time.time() + 40
        parler("D'accord, le PC s'éteint dans 30 secondes. Dis annule l'extinction pour l'arrêter.")
    except Exception:
        log("Extinction impossible :", traceback.format_exc())
        parler("Je n'ai pas réussi à lancer l'extinction, Virus.")


def _commande_extinction(clean):
    """True si la phrase demande de s'eteindre, d'eteindre le PC, ou d'annuler une extinction en cours."""
    c = _sans_acc(clean)
    # annuler l'extinction du PC pendant le decompte
    if time.time() < _extinction_pc["jusqua"] and re.search(r"\bannul\w*\b", c):
        _extinction_pc["jusqua"] = 0.0
        try:
            subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=0x08000000, timeout=10)
        except Exception:
            pass
        parler("D'accord Virus, j'annule l'extinction. Le PC reste allumé.")
        return True
    if re.search(r"\btelechargements?\b", c) or re.search(r"\bdans\s+\d", c):
        return False                                       # "eteins le PC a la fin du telechargement" : une autre commande s'en occupe
    # eteindre le PC
    if re.search(r"\b(?:eteins|eteint|eteindre|arrete|arreter)\b\s+(?:(?:le|l|mon|ce|cet)\s+)?(?:pc|ordi|ordinateur)\b", c):
        _a_confirmer["action"] = _eteindre_pc_apres_accord
        _a_confirmer["refus"] = None
        _a_confirmer["expire"] = time.time() + 30
        parler("Tu veux vraiment éteindre le PC, Virus ? Dis oui ou non.")
        return True
    # s'eteindre soi-meme
    noms = {"jarvis", "javis", "gervis"}
    try:
        n = _sans_acc(NOM_IA).strip()
        if n:
            noms.add(re.escape(n))
    except Exception:
        pass
    if not re.search(r"\b(?:pc|ordi|ordinateur)\b", c) and re.search(
            r"\b(?:eteins|eteint|eteinds|etends|etend|eteindre|ferme|fermes|fermer|quitte|quitter)\s+(?:toi|toit|tois|toie|thoi|%s)\b" % "|".join(sorted(noms, key=len, reverse=True)), c):
        _a_confirmer["action"] = _quitter_jarvis
        _a_confirmer["refus"] = None
        _a_confirmer["expire"] = time.time() + 30
        parler("Tu veux que je m'éteigne, Virus ? Dis oui ou non.")
        return True
    return False


_lecture = {"reste": []}


def _lire_texte_fenetre(h=None):
    """Lit a voix haute le texte de la fenetre qui est devant (bloc-notes, pense-bete, page web, mail...), sans les boutons ni les menus."""
    mod = _module("lecture_ecran")
    if not mod:
        parler("Je n'ai pas le module de lecture, Virus.")
        return
    h = h or mod.fenetre_a_lire()
    if not h:
        parler("Je ne vois aucune fenêtre à lire, Virus.")
        return
    titre = mod.titre_fenetre(h)
    texte = mod.texte_uia(h)
    methode = "accessibilite"
    if len(texte.strip()) < 3:
        try:
            img, _l, _t = _capture_fenetre(h)
            texte = mod.texte_depuis_ocr(_ocr_image(img), img.height)
            methode = "OCR"
        except Exception:
            log("Lecture ecran : OCR en echec", traceback.format_exc())
            texte = ""
    log("Lecture ecran : fenetre '%s', methode %s, %d caracteres" % (titre[:60], methode, len(texte)))
    if len(texte.strip()) < 3:
        parler("Je ne trouve pas de texte à lire dans cette fenêtre, Virus.")
        return
    paquets = mod.decouper(texte, 450)
    _lecture["reste"] = paquets[1:]
    for p in paquets[:1]:
        parler(p)
    if _lecture["reste"]:
        parler("Dis lis la suite pour continuer, ou stop.")


def _lire_ecran_choisi(opt):
    threading.Thread(target=_lire_texte_fenetre, args=(opt[1],), name="lecture-ecran", daemon=True).start()


def _lire_ecran_ou_demander():
    """Plusieurs ecrans avec du contenu : demande lequel lire. Un seul : le lit directement."""
    mod = _module("lecture_ecran")
    liste = mod.fenetres_par_ecran() if mod else []
    if len(liste) >= 2:
        opts = [("Écran %d" % (i + 1), h) for i, (h, _t) in enumerate(liste)]
        _attente_choix["options"] = opts
        _attente_choix["action"] = _lire_ecran_choisi
        _attente_choix["expire"] = time.time() + 60
        _attente_choix["ah"] = 0
        parler("Tu as du contenu sur %d écrans, Virus, de gauche à droite. " % len(liste) +
               " ".join("%d, %s." % (i + 1, mod.nom_court(t)) for i, (_h, t) in enumerate(liste)) + " Lequel je lis ? Dis le numéro.")
        return
    _lire_texte_fenetre(liste[0][0] if liste else None)


def _lire_suite_texte():
    if not _lecture["reste"]:
        parler("Il n'y a plus rien à lire, Virus.")
        return
    paquets, _lecture["reste"] = _lecture["reste"][:1], _lecture["reste"][1:]
    for p in paquets:
        parler(p)
    if _lecture["reste"]:
        parler("Dis lis la suite pour continuer, ou stop.")


def _demande_de_lire_fenetre(dem):
    d = _sans_accents(dem).strip(" .!?,;:")
    if re.search(r"\b(film|films|serie|series|video|videos|playlist|musique|chanson|titre|titres)\b", d):
        return False
    if re.search(r"\b(lis|lit|lire|lie)\b(?:[- ]moi)?\s+(?:la\s+)?suite\b", d) or re.search(r"\b(continue|poursuis)\b.*\blecture\b", d):
        return "suite"
    if len(d.split()) > 10:
        return False
    if re.search(r"\b(lis|lit|lire|lie)\b", d):
        if re.search(r"\b(mail|mails|e-mail|courriel|message|page|article|bloc-notes|bloc notes|blocnote|pense-bete|pense bete|note|notes|document)\b", d):
            return "fenetre"         # une application precise : on lit celle qui est devant
        if re.search(r"\b(ecran|ecrans|fenetre|texte|affiche|ecrit|ca|cela)\b", d):
            return "ecran"           # "lis ce qu'il y a a l'ecran" : on demande lequel s'il y a plusieurs ecrans
    return False


def _premier_plan_yt(fen):
    """Amene la fenetre YouTube devant (celle deja devant si c'en est une), sans la changer de taille."""
    u = ctypes.windll.user32
    fg = u.GetForegroundWindow()
    h = fg if fg in fen else fen[0]
    if u.IsIconic(h):
        u.ShowWindow(h, 9)
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(h)
    time.sleep(0.6)
    return h


def _demander_3etats(question, delai=60):
    """Comme _demander_oui_non, mais renvoie "oui", "non" ou None (pas de reponse)."""
    ev = threading.Event()
    rep = {"r": None}

    def oui():
        rep["r"] = "oui"
        ev.set()

    def non():
        rep["r"] = "non"
        ev.set()
    _attente_oui_non["actif"] = True
    try:
        _a_confirmer["action"] = oui
        _a_confirmer["refus"] = non
        _a_confirmer["expire"] = time.time() + delai
        _a_confirmer["strict"] = True
        _a_confirmer["pas_avant"] = time.time() + 600
        parler(question)
        _a_confirmer["pas_avant"] = time.time() + 2.5
        ev.wait(delai + 2)
    finally:
        _attente_oui_non["actif"] = False
        _a_confirmer["action"] = None
        _a_confirmer["refus"] = None
        _a_confirmer["strict"] = False
        _a_confirmer["pas_avant"] = 0.0
    return rep["r"]


def _fichier_veille_maj():
    return os.path.join(os.path.dirname(LOG_FILE), "surveille_maj.txt")


def _demarrer_veille_maj():
    m = _module("veille_maj")
    if m is not None:
        return m.demarrer({"parler": parler, "log": log, "demander": _demander_3etats})
    return False


def _outils_video():
    return {"parler": parler, "log": log, "verrou": _verrou_actions, "fenetres_youtube": _fenetres_youtube,
            "premier_plan": _premier_plan_yt, "capture": _capture_fenetre, "ocr": _ocr_image,
            "etats": _etats_lecteurs, "plein_ecran": _film_plein_ecran_f, "titre": _titre_fenetre}


def _film_plein_ecran_f():
    """Plein ecran du lecteur YouTube (touche F), comme pour les autres films."""
    import pyautogui
    with _verrou_actions:
        pyautogui.press("f")


def _film_partout(titre):
    """Ouvre un onglet par site (YouTube, puis tes sites de streaming) avec la recherche du film. Aucun film n'est lance."""
    import pyautogui
    import urllib.parse
    pyautogui.FAILSAFE = False
    titre = re.sub(r"\s+", " ", titre).strip(" .,!?:;")
    if not titre:
        parler("Quel film cherches-tu, Virus ?")
        return
    parler("Je cherche %s sur tous tes sites, Virus." % titre)
    ouvert, rate = [], []
    try:
        os.startfile("https://www.youtube.com/results?search_query=" + urllib.parse.quote(titre + " film complet en français"))
        ouvert.append("YouTube")
        time.sleep(3)
    except Exception:
        log("Film partout : YouTube impossible", traceback.format_exc())
        rate.append("YouTube")
    sites = _choix_streaming()
    sites.sort(key=lambda s: 1 if "lozpad" in s[0].lower() else 0)      # Lozpad en dernier : il faut que son onglet soit visible pour utiliser sa barre
    for nom, url in sites:
        try:
            if "hbo" in nom.lower():
                os.startfile("https://www.hbomax.com/search")
                time.sleep(6)
                _copier_texte(titre)
                with _verrou_actions:
                    pyautogui.hotkey("ctrl", "v")
                    time.sleep(0.3)
                    pyautogui.press("enter")
                time.sleep(2)
                ouvert.append(nom)
            elif "lozpad" in nom.lower():
                os.startfile(url)
                h = None
                for _ in range(20):
                    time.sleep(1)
                    h_ = _site_streaming_ouvert()
                    if h_ and "lozpad" in _titre_fenetre(h_).lower():
                        h = h_
                        break
                if not h:
                    rate.append(nom)
                    continue
                time.sleep(2)
                _chercher_par_recherche(h, titre, lambda tx: 0.0)       # tape le titre dans la barre de Lozpad, sans rien lancer
                ouvert.append(nom)
            else:
                os.startfile(url)                                       # autre site ajoute plus tard : on ouvre sa page d'accueil
                ouvert.append(nom + " (accueil seulement)")
                time.sleep(2)
        except Exception:
            log("Film partout : %s impossible" % nom, traceback.format_exc())
            rate.append(nom)
    msg = "C'est ouvert : " + ", ".join(ouvert) + ". Je n'ai lancé aucun film, Virus."
    if rate:
        msg += " Je n'ai pas réussi pour : " + ", ".join(rate) + "."
    parler(msg)


def traiter_commande(txt):
    global ecoute_libre_jusqua
    clean = txt.strip(" ,.!?;:").lower().replace("’", "'")
    if en_parole:
        if time.time() - globals().setdefault("_t_boot", time.time()) < 5.0:
            return
        if len(clean.split()) <= 3 and re.search(r"\b(?:stop|arr[êe]te|tais[- ]toi|chut|silence)\b", clean, re.I):
            arreter_voix()
        return
    # --- le menu "streaming" attend un numero (sans mot de reveil) ---
    if _attente_choix["options"] and _reponse_choix(clean):
        return
    # --- "a quelle heure passe <film>" (sans dire cinema) : horaires du film ; si ce n'est pas un film connu, on continue normalement ---
    if re.search(r"\b(?:à|a)\s+quelle\s+heure\s+(?:passe|passent|joue|jouent|commence|sort)\b", clean) \
            and not re.search(r"\b(?:bus|train|tram|métro|metro|car|facteur|courrier|camion|soleil|lune|marée|maree|avion|livraison|colis|boulanger|poubelle|ordures)\b", clean):
        try:
            _mc0 = _module("cinema_seances")
            if _mc0 is not None and _mc0.repondre(clean, parler, log, film_requis=True):
                return
        except Exception:
            log("Erreur cinema (film) :", traceback.format_exc())
    # --- une confirmation est attendue (ex. suppression) : oui / non, sans mot de reveil ---
    if _a_confirmer["action"] is not None:
        if time.time() < _a_confirmer["expire"]:
            if time.time() < _a_confirmer.get("pas_avant", 0.0):      # juste apres la question : on ignore l'echo de la voix de Jarvis
                return
            _mo = r"(?:oui|oui oui|ouais|ouai|ouep|d'accord|d accord|vas-y|vas y)" if _a_confirmer.get("strict") else _MOTS_OUI
            _mn = r"(?:non|nan|non non)" if _a_confirmer.get("strict") else _MOTS_NON
            if re.search(r"\b(%s|confirme|vas-y|vas y)\b" % _mo, clean):
                act = _a_confirmer["action"]
                _a_confirmer["action"] = None
                _a_confirmer["refus"] = None
                threading.Thread(target=act, name="confirmation", daemon=True).start()
                return
            if re.search(r"\b(%s|annule|laisse|stop)\b" % _mn, clean):
                refus = _a_confirmer.get("refus")
                _a_confirmer["action"] = None
                _a_confirmer["refus"] = None
                if refus:
                    refus()
                parler("D'accord Virus, je ne touche à rien.")
                return
        else:
            _a_confirmer["action"] = None
    # --- la vigie d'erreurs a pose une question ("tu veux que je le regle ?") : oui / non sans mot de reveil
    vg = _module("vigie_ecrans")
    if vg is not None and vg.probleme_en_attente_actif():
        if re.search(r"\b(%s|vas-y|vas y|fais-le|fais le|r[eè]gle|r[eé]pare)\b" % _MOTS_OUI, clean):
            threading.Thread(target=_traiter_probleme_vigie, args=(vg,), name="vigie-reparation", daemon=True).start()
            return
        if re.search(r"\b(%s|laisse|annule|pas maintenant)\b" % _MOTS_NON, clean):
            vg._probleme_en_attente["expire_a"] = 0.0
            parler("D'accord Virus, je laisse.")
            return
    a_reveil = bool(re.search(MOTS_REVEIL, clean, flags=re.I))
    if _silence["actif"]:
        if not a_reveil:
            return
        _silence["actif"] = False
        _silence["sommeil"] = False
        log("Silence : termine (mot de reveil entendu)")
    if not a_reveil:
        if time.time() > ecoute_libre_jusqua:
            return
        # en conversation libre : on ignore les bruits et les mots isoles
        if len(clean) < 8 or len(re.findall(r"\w{2,}", clean)) < 2:
            return

    ecoute_libre_jusqua = time.time() + DUREE_CONVERSATION
    _m_dismoi_jarvis = re.match(r"^dis[- ]moi\s+(?:jarvis|javis|gervis)\b[:,]?\s*(.*)$", clean, flags=re.I)
    dem = re.sub(r"^.*?" + MOTS_REVEIL, "", clean, flags=re.I).strip(" ,.!?;:")
    # Whisper entend "est un Chrome" pour "ouvre Chrome" : seulement pour une phrase courte et un programme connu
    _m_ouv = re.fullmatch(r"(?:est un|c'est un|c est un|es un|et un|ces un|ouvres? un|ou vre|où vrai)\s+(chrome|firefox|edge|discord|unity|steam|spotify)", dem.strip())
    if _m_ouv:
        log("Variante entendue : '%s' pris pour 'ouvre %s'" % (dem, _m_ouv.group(1)))
        dem = "ouvre " + _m_ouv.group(1)

    if _commande_extinction(clean):
        return

    if not dem:
        parler("Oui Virus.")
        return

    # --- alerte telechargement : ouvrir le dernier fichier, eteindre le PC en fin de telechargement ---
    _mt = _module("alerte_telechargement")
    if _mt is not None:
        try:
            if _mt.commande_vocale(dem):
                return
        except Exception:
            log("Erreur commande telechargement :", traceback.format_exc())


    # --- "vide la corbeille" : avec ton accord (oui/non), jamais sans ---
    try:
        if re.search(r"\b(?:vide|vides|vider|videz|vidange)\b.{0,25}\bcorbeille\b", clean) and not re.search(r"\b(?:r[ée]cup[èe]r\w*|restaur\w*|retrouv\w*)\b", clean):
            threading.Thread(target=_vider_corbeille_avec_accord, name="vider-corbeille", daemon=True).start()
            return
    except Exception:
        log("Erreur corbeille :", traceback.format_exc())

    # --- competences que Jarvis s'est deja apprises tout seul ---
    try:
        _ap0 = _module("apprentissage_jarvis")
        _c0 = _ap0.competence_connue(dem) if _ap0 is not None else None
        if _c0 is not None:
            threading.Thread(target=_ap0.executer_connue, args=(_c0, parler, log, _demander_oui_non), name="competence", daemon=True).start()
            return
        if _ap0 is not None and _ap0.demande_sur_le_pc(dem):
            _apprendre_en_fond(dem)
            return
    except Exception:
        log("Erreur competence apprise :", traceback.format_exc())

    # --- "ramene la fenetre de la musique" ---
    try:
        if _contient(dem, "musique", "playlist", "lecteur", "fenêtre", "fenetre") and _contient(dem, "ramène", "ramene", "réaffiche", "reaffiche", "fais voir", "remets", "montre", "affiche") and not _contient(dem, "page", "lien", "recette", "source", "site"):
            if _ramener_fenetre_musique():
                parler("Voilà la fenêtre de la musique, %s." % NOM_USER)
            else:
                parler("Je ne trouve pas de fenêtre cachée, %s." % NOM_USER)
            return
    except Exception:
        log("Erreur ramener musique :", traceback.format_exc())

    # --- "ouvre la page / le lien / la source" : affiche la page d'ou vient la derniere reponse ; recettes dictees ---
    try:
        _ms = _module("sources_jarvis")
        if _ms is not None:
            if _ms.est_demande_page(dem):
                if _ms.ouvrir_page(dem, parler, log):
                    return
            _ms.noter_demande(dem)
        _mr = _module("recettes_jarvis")
        if _mr is not None and _mr.est_demande_recette(dem):
            def _recette_travail(_q=dem, _m=_mr):
                try:
                    if not _m.repondre(_q, parler, log):
                        parler("Je ne peux pas chercher de recette pour l'instant, " + NOM_USER + ".")
                except Exception:
                    log("Erreur recette :", traceback.format_exc())
            threading.Thread(target=_recette_travail, name="recette", daemon=True).start()
            return
        if _ms is not None and _ms.ouvrir_sujet(dem, parler, log):
            return
    except Exception:
        log("Erreur recettes / sources :", traceback.format_exc())

    # --- renfort API Gemini direct (2-4 s, sans Chrome) ---
    if _RE_LONG_GEMINI.search(dem) and not _RE_PAS_LONG.search(dem) and not re.match(r"^(ouvre|lance|ferme|cr[ée]e|supprime|[ée]cris)\b", dem, re.I):
        if _gemini_long(dem):
            return
    _m_gem = _m_dismoi_jarvis or re.match(
        r"^(?:demande [?a] gemini|demande gemini|question [?a] gemini|pose une question [?a] gemini|appelle gemini|mode cerveau|r[?e]fl[?e]chis(?: bien)?|(?:donne[- ]moi|fais[- ]moi|[?e]cris[- ]moi|cr[?e]e[- ]moi|lance)?\s*(?:une\s+)?commande\s+powershell)\b[:,]?\s*(.*)$",
        dem,
        flags=re.I
    )
    if _m_gem:
        _q_gem = (_m_gem.group(1) or "").strip() or dem
        _g = _module("gemini_api")
        if _g is not None and hasattr(_g, "demander_gemini_direct"):
            threading.Thread(target=_g.demander_gemini_direct, args=(_q_gem, parler, _nettoyer_texte, log, _a_confirmer), name="gemini-api", daemon=True).start()
            return

    # --- meteo directe Hautmont (prioritaire, 0,4 s) ---
    if _contient(dem, "météo", "meteo", "température", "temperature", "quel temps", "pluie", "prévisions", "previsions") and not _contient(dem, "carte", "gpu", "processeur", "cpu", "pc", "ordinateur", "vram") and not _contient(dem, ".exe", "exécutable", "executable", "logiciel", "application", "programme", "crée", "cree", "fabrique"):
        _g = _module("gemini_api")
        if _g is not None and hasattr(_g, "_meteo_directe_hautmont"):
            _m_txt = _g._meteo_directe_hautmont()
            if _m_txt:
                parler(_m_txt)
                return
            try:
                if _g._ville_meteo() is None:
                    parler("Je ne connais pas ta ville, " + NOM_USER + ". Dis : ma ville est, suivi du nom de ta ville.")
                    return
            except Exception:
                pass

    # --- "que s'est-il passe ?" : resume des dernieres minutes ---
    if re.search(r"(?:qu'est[- ]ce qui|que|qu'est[- ]ce que)\s.*(?:s'est[- ]il pass[ée]|s'est pass[ée]|tu as fait|t'as fait)|derni[èe]res? (?:actions?|commandes?|choses?|demandes?)|(?:qu'as|qu'est[- ]ce que)[- ]?tu (?:viens de |as )?fait|ce que tu viens de faire|r[ée]sume.*derni[èe]res minutes", dem, re.I):
        for _i, _ph in enumerate(_resume_recent()):
            parler(_ph, debut=(_i == 0))
        return
    # --- sommeil : Jarvis se tait et ne reagit plus qu'au mot "Jarvis" ---
    if re.search(r"(?:\b(?:mets?|passe|restes?|reste)[- ]?(?:toi)?\s*(?:en\s+)?(?:mode\s+)?(?:sommeil|veille)\b|^\s*(?:dors|endors[- ]toi|va dormir)\b|\bmode (?:sommeil|veille)\b)", dem, re.I):
        parler("D'accord Virus, je dors. Dis Jarvis pour me réveiller.")
        threading.Thread(target=_mode_sommeil, name="mode-sommeil", daemon=True).start()
        return
    # --- "cherche X sur YouTube" / "cherche une video de X" : ouvre la page de resultats YouTube (rien n'est lance) ---
    if _contient(dem, "cherche", "recherche", "trouve", "trouves") and not _contient(
            dem, "film", "musique", "chanson", "fichier", "dossier", "ordinateur", " pc", "télécharge", "telecharge", "ferme") \
            and (_contient(dem, "youtube", "you tube") or re.search(r"\bvid[ée]os?\s+(de|des|du|sur|d')", dem)):
        _q = re.sub(r"\b(jarvis|s'il te plaît|s'il te plait|stp|please)\b", " ", dem)
        _q = re.sub(r"\bsur\s+you\s?tube\b|\bdans\s+you\s?tube\b|\byou\s?tube\b", " ", _q)
        _q = re.sub(r"^\W*(?:peux-tu|peux tu|tu peux)?\s*(?:me\s+)?(?:cherche|recherche|trouve)\w*(?:-moi)?\s+", "", _q.strip())
        _q = re.sub(r"^(?:moi\s+)?(?:une?|des|les?)?\s*vid[ée]os?\s*(?:de|des|du|sur|d')?\s*", "", _q)
        _q = re.sub(r"\s+", " ", _q).strip(" .,!?:;")
        if _q:
            import urllib.parse as _up
            os.startfile("https://www.youtube.com/results?search_query=" + _up.quote(_q))
            parler("Voilà la recherche YouTube : %s." % _q)
        else:
            parler("Que dois-je chercher sur YouTube, Virus ?")
        return

    # --- surveillance des fenetres de mise a jour (activee seulement si tu le demandes) ---
    _dm = _sans_accents(dem)
    if re.search(r"mises? a jour", _dm) and re.search(r"surveill|previens|alerte", _dm):
        _m_maj = _module("veille_maj")
        if _m_maj is not None:
            if re.search(r"\b(arrete|stop|desactive|coupe|plus de)\b", _dm):
                _m_maj.arreter()
                try:
                    with open(_fichier_veille_maj(), "w", encoding="utf-8") as _f:
                        _f.write("non")
                except Exception:
                    pass
                parler("C'est arrêté, Virus. Je ne surveille plus les mises à jour.")
            else:
                try:
                    with open(_fichier_veille_maj(), "w", encoding="utf-8") as _f:
                        _f.write("oui")
                except Exception:
                    pass
                _demarrer_veille_maj()
                parler("C'est activé, Virus. Si une fenêtre de mise à jour apparaît, je te préviens et je te demande oui ou non.")
            return
    # --- video YouTube : cliquer sur le N-ieme lien, reculer / avancer, stop video ---
    _cv = _module("controle_video")
    if _cv is not None:
        _dr = _sans_accents(dem)
        if len(dem.split()) <= 6 and not _contient(dem, "musique", "chanson", "piste", "morceau", "volume", "playlist") and (
                re.search(r"\bselection\b.{0,12}\bvideos?\b|\bvideos?\b.{0,12}\b(suivante?|precedente?)\b|\b(retour|retourne|reviens)\b.{0,15}\b(selection|resultats?|liste des videos)\b", _dr)
                or (re.fullmatch(r"\W*(jarvis\W+)?(suivante?|precedente?)\W*", _dr) and (_fenetres_youtube() or _cv.actif()))):
            threading.Thread(target=_cv.revenir_selection, args=(_outils_video(),), name="retour_selection", daemon=True).start()
            return
        _dsa = _sans_accents(dem)
        if re.search(r"(retour|retourne|reviens|revenir|va|aller|vas)\w*\W+(\w+\W+){0,3}accueil", _sans_accents(dem)) and (_contient(dem, "youtube", "you tube") or _fenetres_youtube()):
            os.startfile("https://www.youtube.com/")
            parler("Voilà l'accueil de YouTube, Virus.")
            return
        if re.search(r"(enleve|cache|supprime|retire|efface|masque|ferme)\w*\W+(les\W+)?(chiffres|numeros?)", _dsa):
            threading.Thread(target=_cv.cacher, args=(_outils_video(),), name="cache_numeros", daemon=True).start()
            return
        if re.search(r"numerot|(montre|affiche|mets|met|donne|ajoute)\w*\W+(moi\W+)?(les\W+|des\W+)?(chiffres|numeros?)", _dsa):
            threading.Thread(target=_cv.afficher, args=(_outils_video(),), name="numeros_ecran", daemon=True).start()
            return
        if _cv.actif() and not _contient(dem, "musique", "volume", "son ", "film", "ferme"):
            _num = _cv.numero(dem)
            if _num:
                threading.Thread(target=_cv.cliquer_numero, args=(_num, _outils_video()), name="clic_numero", daemon=True).start()
                return
        if (_contient(dem, "clique", "cliquer", "clic", "ouvre", "lance", "mets", "choisis", "sélectionne", "selectionne")
                or len(dem.split()) <= 4) \
                and _contient(dem, "lien", "vidéo", "video", "résultat", "resultat") \
                and not _contient(dem, "playlist", "musique", "chanson", "film", "ferme", "droit"):
            _n_ord = _cv.ordinal(dem)
            if _n_ord:
                threading.Thread(target=_cv.cliquer_video, args=(_n_ord, _outils_video()), name="clic_video", daemon=True).start()
                return
        if len(dem.split()) <= 5 and not _contient(dem, "son", "volume", "musique", "ferme") and re.search(r"\b(descends?|descendre|d[ée]file|d[ée]filer|page suivante|remonte|remonter|page pr[ée]c[ée]dente)\b", dem):
            _sens = -1 if re.search(r"remonte|remonter|pr[ée]c[ée]dente", dem) else 1
            threading.Thread(target=_cv.defiler, args=(_sens, _outils_video()), name="defile_video", daemon=True).start()
            return
        _saut = _cv.saut(dem)
        if _saut:
            threading.Thread(target=_cv.sauter, args=(_saut[0], _saut[1], _outils_video()), name="saut_video", daemon=True).start()
            return
    if _contient(dem, "vidéo", "video", "film") and _contient(dem, "stop", "stoppe", "arrête", "arrete") \
            and not _contient(dem, "ferme", "fermer", "cherche", "trouve", "télécharge", "telecharge"):
        _et = _etats_lecteurs()
        if _et is not None and not _et:
            parler("Aucune vidéo n'est en route, Virus.")
        elif _et is not None and 4 not in _et:
            parler("Elle est déjà en pause, Virus.")
        else:
            _touche_media(0xB3)
            parler("Vidéo en pause, Virus.")
        return

    # --- arreter la voix ---
    if _contient(dem, "stop", "arrête", "arrete", "tais-toi", "tais toi", "silence") and not _contient(
            dem, "musique", "playlist", "chanson", "lecteur", "film", "discord", "firefox", "chrome", "spotify"):
        arreter_voix()
        return

    # --- erreur Windows a l'ecran : "regle l'erreur", "regarde l'erreur et cherche la solution"... ---
    if _contient(dem, "erreur", "problème", "probleme") and _contient(
            dem, "règle", "regle", "corrige", "répare", "repare", "occupe", "traite", "solution", "regarde", "résous", "resous"):
        vg2 = _module("vigie_ecrans")
        if vg2 is not None and (vg2.probleme_en_attente_actif() or vg2.chercher_probleme_actuel()):
            threading.Thread(target=_traiter_probleme_vigie, args=(vg2,), name="vigie-reparation", daemon=True).start()
        else:
            parler("Je ne vois aucune fenêtre d'erreur à l'écran, Virus.")
        return

    # --- films : lire les titres de la page / lancer un film (clic sur le film puis sur le lecteur) ---
    if (_contient(dem, "page d'accueil", "l'accueil", "autre film", "un autre film", "change de film", "retour aux films", "revenir aux films", "retour menu", "retour au menu", "retour du menu", "retour le menu", "menu des films", "ferme le film", "arrête le film", "arrete le film", "quitte le film", "stoppe le film")
            or re.search(r"\bretour\b.*\b(accueil|menu)\b|\b(accueil|menu)\b.*\bretour\b|\bretourne\b.*\b(accueil|menu)\b|\b(reviens|revenir|revient)\b.*\b(accueil|menu)\b", dem)):
        if not _retour_accueil_films():
            log("Films : retour accueil demande mais aucune fenetre de navigateur trouvee")
            parler("Je ne trouve pas la fenêtre du site, Virus. Je n'ai rien fait.")
        return
    if _contient(dem, "scanne la page", "scanne toute la page", "scanne tout", "scan la page", "mémorise la page", "memorise la page", "mémorise les films", "memorise les films", "scanne les films", "relis toute la page"):
        _h_s = _fenetre_films_prete()
        if _h_s:
            _n_s = _scan_page_complete(_h_s)
            parler("J'ai mémorisé %d titres, Virus. Dis-moi lequel lancer." % len(_n_s))
        return
    _d_l = _sans_accents(dem).strip(" .!?,;:")
    _lire_ecran = len(_d_l.split()) <= 6 and bool(re.search(r"\b(lis|lit|lie|lille|lire|li|lis-moi)\b.*\b(films?|titres?|images?|ecran)\b", _d_l))      # Whisper entend "Lille" pour "lis"
    if _lire_ecran and _fenetre_films():
        _lire_les_films()
        return
    if _contient(dem, "lis-moi les films", "lis moi les films", "lis les films", "lis les titres", "lis-moi les titres", "quels films", "quels sont les films", "les titres des films", "quelle série", "quelles séries", "quels sont les titres"):
        _lire_les_films()
        return
    try:
        _quoi_lire = _demande_de_lire_fenetre(dem)
    except Exception:
        _quoi_lire = False
    if _quoi_lire:
        try:
            if _quoi_lire == "suite":
                _lire_suite_texte()
            elif _quoi_lire == "ecran":
                _lire_ecran_ou_demander()
            else:
                _lire_texte_fenetre()
        except Exception:
            log("Lecture ecran : erreur", traceback.format_exc())
            parler("Je n'ai pas réussi à lire cette fenêtre, Virus.")
        return
    _parle_musique = _contient(dem, "musique", "playlist", "chanson", "morceau", "radio") and not _contient(dem, "film", "série", "serie", "clique")
    if _contient(dem, "lance", "mets", "met ", "regarde", "joue", "clique", "ouvre") and not _parle_musique and _lancer_film(dem):
        return
    _d_d = _sans_accents(dem).strip(" .!?,;:")
    _ressemble_descends = bool(re.search(r"\b(descends|descend|redescends|plus bas|descendre|remonte|remonter|monte la page|plus haut)\b", dem)) or (
        len(_d_d.split()) <= 4 and bool(re.search(r"\b(dissons?|dissent|decent|decents|descent|descants?|dessen|dessan|desan|dessans?|des sons?|decend|decans?|descans?|dis sons?|disent)\b", _d_d)))     # Whisper entend "dissons" / "decent" pour "descends"
    if _ressemble_descends and not _contient(dem, "volume") and _defiler_films(dem):
        return
    # --- streaming : menu de choix (1, 2, 3...) si tes sites sont dans les reglages ---
    _d_s = _sans_accents(dem).strip(" .!?,;:")
    _ressemble_streaming = "streaming" in _d_s or (len(_d_s.split()) <= 3 and bool(re.search(
        r"\b(strip|string|strim\w*|stream\w*|streming|screaming|strea\w*|stri|str|st)\b", _d_s)))     # Whisper entend souvent "strip" ou "string"
    if _ressemble_streaming and not _contient(dem, "ferme", "fermer"):
        if _site_streaming_ouvert():
            log("Streaming : site deja ouvert, ordre ignore")
            parler("Il y a déjà un site de streaming ouvert, Virus.")
            return
        if _proposer_streaming():
            return
    # --- liens perso (streaming, sites ajoutes par la personne) ---
    nom_l, url_l = _lien_demande(dem)
    if url_l and _contient(dem, "ouvre", "lance", "mets", "met ", "va sur", "affiche", "regarde", "allume", "démarre", "demarre"):
        parler("J'ouvre %s, Virus." % nom_l)
        try:
            os.startfile(url_l)
        except Exception:
            log("Lien impossible a ouvrir :", url_l, traceback.format_exc())
            parler("Je n'ai pas réussi à ouvrir ce lien, Virus.")
        return

    # --- Discord : envoyer un message (avec confirmation) ---
    if _commande_maj_discord(dem):
        return
    if _commande_ouvrir_discord(dem):
        return
    if _commande_discord(txt, dem):
        return

    # --- fermer une application (avec verification : on ne dit "fait" que si c'est vrai) ---
    dem_f = re.sub(r"[,;.!?\-]+", " ", dem)
    if re.search(r"\b(ferme|fermes|fermer|quitte|quitter|éteins|eteins|éteindre|eteindre|éteint|arrête|arrete|arrêter|arreter|stoppe|stopper|coupe|coupes)\b", dem_f):
        cible = None
        if _contient(dem_f, "playlist", "musique", "chanson", "lecteur"):
            cible = _app_de_la_musique()
            if cible is None and _etats_lecteurs():
                # Firefox donne un identifiant illisible : on ferme le navigateur ouvert (celui du reglage d'abord)
                pref = (_REGLAGES.get("navigateur") or "").lower()
                ordre = sorted((a for a in _APPS_FERMABLES if a[2] in ("Firefox", "Chrome", "Edge")),
                               key=lambda a: 0 if a[2].lower() == pref else 1)
                for mots, exe, nom in ordre:
                    if _processus_present(exe):
                        cible = (exe, nom)
                        break
            if cible is None:
                log("Fermer la musique : aucun lecteur trouve")
                parler("Il n'y a pas de musique en cours, Virus. Aucun lecteur n'est en route.")
                return
        else:
            for mots, exe, nom in _APPS_FERMABLES:
                if any(re.search(r"\b" + re.escape(m) + r"\b", dem_f) for m in mots):
                    cible = (exe, nom)
                    break
        if cible is not None:
            res = _fermer_application(cible[0])
            log("Fermer", cible[1], ":", res)
            if res == "fermee":
                parler("%s est fermé, Virus." % cible[1])
            elif res == "absente":
                parler("%s n'est pas ouvert, Virus." % cible[1])
            else:
                parler("%s ne veut pas se fermer, Virus." % cible[1])
            return
        if cible is None and _fermer_programme(dem_f):
            return

    # --- quelle chanson joue ? ---
    if _contient(dem, "qui chante", "quelle chanson", "quel est le titre", "c'est quoi cette chanson", "c'est quoi cette musique",
                 "quelle musique", "titre de la chanson", "nom de la chanson", "c'est quoi comme chanson", "qui est l'artiste",
                 "qui est le chanteur", "nom du chanteur", "quel chanteur"):
        time.sleep(0.2)
        ph = _phrase_morceau()
        parler(("En ce moment : " + ph) if ph else "Aucun lecteur n'est en route, Virus.")
        return

    # --- cinema (salles, seances, films a l'affiche) : question d'information sur internet, PAS une recherche de streaming ---
    if _contient(dem, "cinéma", "cinema", "à l'affiche", "a l'affiche", "séance", "seance") \
            and not _contient(dem, "streaming", "tous mes sites", "tous les sites", "tous tes sites", "youtube", "netflix", "ouvre", "lance"):
        def _cinema_travail(_q=dem):
            try:
                _mc = _module("cinema_seances")      # lit la page de la salle (films + seances du jour)
                if _mc is not None and _mc.repondre(_q, parler, log):
                    return
            except Exception:
                log("Erreur cinema :", traceback.format_exc())
            _g_c = _module("gemini_api")             # sinon : recherche internet comme avant
            if _g_c is not None and hasattr(_g_c, "demander_gemini_direct"):
                _g_c.demander_gemini_direct(_q, parler, _nettoyer_texte, log, _a_confirmer)
        threading.Thread(target=_cinema_travail, name="cinema", daemon=True).start()
        return

    # --- film : cherche le film sur tous les sites (YouTube + sites de streaming enregistres), un onglet par site ---
    if (_contient(dem, "où voir", "ou voir", "où regarder", "ou regarder") or (_contient(dem, "film") and _contient(
            dem, "partout", "tous les sites", "tous mes sites", "tous tes sites"))):
        _mp = re.search(r"\bfilms?\s+(?:de|du|des|d'|intitulé|qui s'appelle|:)?\s*(.+)$", dem, re.I) or re.search(r"\b(?:voir|regarder)\s+(.+)$", dem, re.I) \
              or re.search(r"\b(?:cherche|trouve)(?:-moi)?\s+(.+)$", dem, re.I)
        _t_p = re.sub(r"\b(?:partout|sur tous (?:les|mes) sites|sur tous tes sites|le film|un film|s'il te plaît|s'il te plait)\b", " ", (_mp.group(1) if _mp else ""), flags=re.I)
        threading.Thread(target=_film_partout, args=(_t_p,), name="film_partout", daemon=True).start()
        return

    # --- film : ouvre la page YouTube du film (on le regarde, on ne le telecharge pas) ---
    if _contient(dem, "film") and _contient(dem, "télécharge", "telecharge", "télécharger", "telecharger"):
        parler("Je ne télécharge pas de films, Virus. Dis : cherche le film, suivi du titre, et je le cherche sur tous tes sites.")
        return
    if _contient(dem, "film") and _contient(dem, "cherche", "trouve", "mets", "met ", "lance", "ouvre", "regarde", "regarder", "montre", "voir", "passe") \
            and not _contient(dem, "ferme", "fermer", "éteins", "eteins", "arrête", "arrete", "pause"):
        _mf = re.search(r"\bfilms?\s+(?:de|du|des|d'|intitulé|qui s'appelle|qui s'intitule|:)?\s*(.+)$", dem, re.I)
        _titre_film = (_mf.group(1) if _mf else "").strip(" .!?")
        if _titre_film or not _contient(dem, "un film", "le film", "ce film"):
            try:
                threading.Thread(target=_film_partout, name="film_partout", daemon=True, args=(_titre_film,)).start()
            except Exception:
                log("Film : impossible de demarrer :", traceback.format_exc())
                parler("Je n'arrive pas à chercher ce film, Virus.")
            return

    # --- musique / lecteur multimedia ---
    if _contient(dem, "musique", "playlist", "chanson") and not _contient(
            dem, "suivant", "suivante", "prochaine", "précédent", "precedent", "précédente", "precedente",
            "éteins", "eteins", "éteindre", "eteindre", "éteint", "ferme", "fermer", "arrête", "arrete", "arrêter", "stoppe", "stopper", "coupe", "coupes"):
        global _derniere_playlist
        _et = _etats_lecteurs()
        if _et and 4 not in _et:
            # un lecteur est en pause : "mets la musique" = la remettre en lecture (sans ouvrir de nouvelle fenetre)
            _touche_media(0xB3)
            time.sleep(1.2)
            _ap = _etats_lecteurs()
            log("Musique demandee, lecteur en pause : etats avant =", _et, "apres =", _ap)
            if _ap and 4 in _ap:
                parler("C'est reparti.")
            else:
                parler("J'ai appuyé sur lecture, mais la musique ne repart pas, Virus.")
            return
        if _et or (time.time() - _derniere_playlist) < 90:
            log("Musique demandee mais un lecteur est deja en route (ou vient d'etre lance) : ordre ignore", _et)
            if _et:
                parler("Un lecteur est déjà en lecture, Virus. Dis pause ou ferme le film si tu veux de la musique.")
            return
        _derniere_playlist = time.time()
        if _proposer_playlists():
            return
        if _url_playlist():
            parler("Je lance ta playlist, Virus.")
            _lancer_playlist_discret()
        else:       # pas de playlist enregistree : on cherche ce qui est demande sur YouTube
            import urllib.parse
            q = re.sub(r"^.*?(?:musique|chanson|playlist)\s*(?:de|du|des|d'|:)?\s*", "", dem).strip(" .!?")
            parler("J'ouvre YouTube pour %s, Virus." % (q or "de la musique"))
            try:
                os.startfile("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q or "musique"))
            except Exception:
                log("Recherche musique impossible :", traceback.format_exc())
        return
    if _contient(dem, "suivant", "suivante", "prochaine", "passe la", "skip"):
        if _piste_suivante():
            time.sleep(0.6)
            ph = _phrase_morceau()
            parler(("Piste suivante : " + ph) if ph else "Piste suivante.")
        else:
            parler("Il n'y a pas de piste suivante dans cette lecture, Virus.")
        return
    if re.search(r"\b(?:piste|chanson|morceau|titre)\s+(?:pr[\u00e9e]c[\u00e9e]dent(?:e)?|d'avant)\b|\b(?:reviens|retourne)\s+en\s+arri[\u00e8e]re\b|\bretour\s+en\s+arri[\u00e8e]re\b", dem, re.I):
        if _piste_precedente():
            time.sleep(0.6)
            ph = _phrase_morceau()
            parler(("Piste précédente : " + ph) if ph else "Piste précédente.")
        else:
            parler("Je n'ai pas réussi à revenir en arrière, Virus.")
        return
    if _contient(dem, "pause", "mets en pause", "reprends la lecture", "reprends la musique") or dem in ("lecture", "play"):
        global _pause_voulue
        _pause_voulue = bool(_contient(dem, "pause"))
        veut_pause = _pause_voulue
        avant = _etats_lecteurs()
        if avant is not None and not avant:
            log("Lecture/pause : aucun lecteur ouvert")
            if veut_pause:
                parler("Aucun lecteur n'est en route, Virus.")
            elif _demander_oui_non("Aucun lecteur n'est en route, Virus. Tu veux que je lance ta playlist ?"):
                _lancer_playlist_discret()
                parler("C'est lancé, Virus.")
            else:
                parler("D'accord, Virus.")
            return
        if avant is not None and veut_pause and 4 not in avant:
            parler("Rien ne joue en ce moment, Virus.")
            return
        if avant is not None and not veut_pause and 4 in avant:
            parler("La musique joue déjà, Virus.")
            return
        _touche_media(0xB3)
        time.sleep(1.2)
        apres = _etats_lecteurs()
        log("Lecture/pause : etats avant =", avant, "apres =", apres)
        if apres is None or avant is None:
            parler("C'est fait, Virus.")
        elif veut_pause and 4 not in apres:
            parler("Musique en pause.")
        elif (not veut_pause) and 4 in apres:
            parler("C'est reparti.")
        else:
            parler("La musique joue, Virus." if 4 in apres else "La musique est en pause, Virus.")
        return

    # --- son : volume d'une application, puis volume du PC ---
    if _contient(dem, "chrome", "crôme", "crome", "youtube", "firefox", "spotify", "discord", "vlc", "edge") and _contient(
            dem, "volume", "son", "baisse", "monte", "coupe", "remets", "augmente", "diminue", "muet"):
        if _action("volume_app", "regler_volume_application", dem, parler):
            return

    if _contient(dem, "baisse", "monte", "augmente", "diminue", "volume", "mets le son", "coupe le son", "muet", "plus fort", "moins fort"):
        parler(regler_son(dem))
        return

    if _contient(dem, "quelle date", "quel date", "la date", "quel jour", "quelle jour", "on est quel", "on est quelle", "on est le", "on est le combien", "le combien on est", "date d'aujourd", "date du jour", "quantième", "quantieme", "what day", "what date", "what's the date", "whats the date", "today's date", "the date today"):
        now = datetime.datetime.now()
        jours = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
        mois = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
        parler("Nous sommes %s %d %s %d, Virus." % (jours[now.weekday()], now.day, mois[now.month - 1], now.year))
        return
    if "heure" in dem or re.search(r"\bwhat(?:['’]?s|\s+is)?\s+the\s+time\b|\bwhat\s+time\b|\btime\s+is\s+it\b|\bcurrent\s+time\b|\bthe\s+time\s+now\b", dem, re.I):
        now = datetime.datetime.now()
        parler("Il est %d heures %d, Virus." % (now.hour, now.minute))
        return

    # --- recuperation de fichiers supprimes (PhotoRec) : cherche sur C:, range ce qui est retrouve sur un autre disque ---
    if _contient(dem, "récup", "recup", "retrouv", "restaur") \
            and _contient(dem, "supprim", "effac", "corbeille", "perdu", "disparu") \
            and not _contient(dem, "mot de passe", "compte", "mail", "message", "téléphone", "telephone"):
        try:
            _mr = _module("recuperation")
            if _mr is None:
                raise RuntimeError("module absent")
            _mr.lancer(dem, parler, log)
        except Exception:
            log("Erreur recuperation :", traceback.format_exc())
            parler("Je n'ai pas réussi à lancer la récupération, Virus.")
        return

    # --- supprimer un dossier / fichier du bureau (corbeille, avec confirmation) ---
    if (_contient(dem, "supprime", "supprimer", "efface", "effacer", "enlève", "enleve", "jette")
            or re.search(r"\bsu+p+r?i+m", dem)) and _contient(
            dem, "dossier", "répertoire", "repertoire", "fichier"):
        _preparer_suppression(dem)
        return

    # --- cle Gemini : ouvre la fenetre pour la coller (voix : « mets ma cle Gemini ») ---
    if re.search(r"\b(mets?|mettre|entrer|rentrer|saisir|ajouter|donner|changer|modifier|enregistrer)\b.{0,25}\b(cl[ée]|clef)\b.{0,20}\b(g[ée]mini|jemini|djemini)\b|\b(cl[ée]|clef)\s+(de\s+)?(g[ée]mini|jemini)\b", dem, re.I):
        try:
            _py = sys.executable or "python"
            _pw = os.path.join(os.path.dirname(_py), "pythonw.exe")
            subprocess.Popen([_pw if os.path.isfile(_pw) else _py, os.path.join(DOSSIER_SCRIPTS, "gemini_fenetre.py")], cwd=DOSSIER_SCRIPTS)
            parler("Voilà, colle ta clé Gemini dans la fenêtre.")
        except Exception as e:
            log("Fenêtre clé Gemini : impossible de l'ouvrir :", e)
            parler("Je n'arrive pas à ouvrir la fenêtre de la clé.")
        return
    # --- creer un dossier / fichier sur le bureau (direct, sans souris) ---
    if (_contient(dem, "image", "icône", "icone", "logo", "illustration", "dessin") and _contient(dem, "génère", "genere", "générer", "crée", "cree", "créer", "creer", "fais", "fait", "dessine", "dessiner")) \
            or (_contient(dem, "photo") and _contient(dem, "génère", "genere", "générer", "generer", "crée", "cree", "créer", "creer")):
        sujet = re.sub(r"^.*?(?:image|ic[ôo]ne|logo|illustration|dessin|photo)\s*(?:de\s+|d'|du\s+|des\s+)?", "", dem, flags=re.I)
        sujet = re.sub(r"\b(?:sur|dans|au|à|du)\s+(?:le\s+|mon\s+|ton\s+)?bureau\b", "", sujet, flags=re.I).strip(" .!?,")
        if not sujet:
            parler(f"Quelle image veux-tu que je génère, {NOM_USER} ?")
            return
        parler(f"Je génère ton image, {NOM_USER}, laisse-moi quelques secondes.")
        def _run_gen_direct(s):
            try:
                out_path = os.path.join(_dossier_bureau(), f"image_jarvis_{int(time.time())}.png")
                _ancien = r"{{AVATAR}}\gen_image.py"
                if os.path.exists(_ancien) and os.path.exists(r"{{AVATAR}}\venv\Scripts\python.exe"):
                    # PC du concepteur : outil d'origine (inchange)
                    subprocess.run([r"{{AVATAR}}\venv\Scripts\python.exe", _ancien, s], timeout=60, creationflags=0x08000000)
                    src = os.path.join(_dossier_bureau(), "app_icon.png")
                    if os.path.exists(src):
                        os.replace(src, out_path)
                else:
                    # autres PC : creation en ligne, sans carte graphique
                    _ici = os.path.dirname(os.path.abspath(__file__))
                    subprocess.run([sys.executable, os.path.join(_ici, "gen_image_web.py"), s, out_path], timeout=180, creationflags=0x08000000)
                if os.path.exists(out_path):
                    parler(f"C'est fait, ton image est prête sur ton bureau, {NOM_USER}.")
                else:
                    parler(f"La génération n'a pas abouti, {NOM_USER}.")
            except Exception:
                parler(f"Il y a eu un souci pendant la création de l'image, {NOM_USER}.")
        threading.Thread(target=_run_gen_direct, args=(sujet,), daemon=True).start()
        return
    if _contient(dem, "désinstalle", "desinstalle", "désinstaller", "desinstaller", "supprime le logiciel", "supprimer le logiciel") and not _contient(dem, "dossier", "fichier", "image", "musique"):
        app_nom = re.sub(r"^.*?(?:d[ée]sinstalle(?:r)?|supprime(?:r)?\s+le\s+logiciel)\s+(?:le\s+logiciel\s+|l'application\s+|le\s+|la\s+|l')?", "", dem, flags=re.I).strip(" .!?,")
        if not app_nom:
            parler("Quel logiciel veux-tu que je désinstalle, Virus ?")
            return
        parler(f"Je lance la désinstallation de {app_nom}, Virus.")
        def _uninstall_worker(nom):
            try:
                res = subprocess.run(["winget", "uninstall", "--name", nom, "--accept-source-agreements", "--silent"], capture_output=True, text=True, timeout=180, creationflags=0x08000000)
                if res.returncode == 0:
                    parler(f"C'est fait, {nom} a été complètement désinstallé de ton PC, Virus.")
                else:
                    subprocess.Popen(["explorer.exe", "ms-settings:appsfeatures"], creationflags=0x08000000)
                    parler(f"Je n'ai pas pu le retirer automatiquement, je t'ai ouvert la liste des applications Windows pour {nom}, Virus.")
            except Exception:
                parler(f"Il y a eu un souci pendant la désinstallation de {nom}, Virus.")
        threading.Thread(target=_uninstall_worker, args=(app_nom,), daemon=True).start()
        return
    if _contient(dem, "télécharge", "telecharge", "télécharger", "telecharger", "installe", "installer") and not _contient(dem, "image", "musique", "playlist", "vidéo", "video", "film"):
        app_nom = re.sub(r"^.*?(?:t[ée]l[ée]charge(?:r)?|installe(?:r)?)\s+(?:le\s+logiciel\s+|l'application\s+|le\s+|la\s+|l'|un\s+|une\s+)?", "", dem, flags=re.I).strip(" .!?,")
        if not app_nom:
            parler("Quel logiciel veux-tu que je télécharge, Virus ?")
            return
        _veut_installer = _contient(dem, "installe", "installer")
        if not _veut_installer:
            # Telechargement seul : cherche sur Internet, demande l'accord, verifie, range dans Bureau\\Téléchargement Jarvis
            try:
                threading.Thread(target=_module("telechargeur_jarvis").telecharger, name="telechargeur", daemon=True,
                                 args=(app_nom, False, parler, _demander_oui_non, log, _dossier_bureau)).start()
            except Exception as _e:
                log("Telechargeur : impossible de demarrer :", _e)
                parler("Je n'arrive pas à lancer le téléchargement, Virus.")
            return
        parler(f"Je m'occupe d'installer {app_nom}, Virus.")
        def _install_worker(nom):
            try:
                # 1. Tentative officielle via winget
                res = subprocess.run(["winget", "install", "--name", nom, "--accept-package-agreements", "--accept-source-agreements", "--silent"], capture_output=True, text=True, timeout=180, creationflags=0x08000000)
                if res.returncode == 0:
                    parler(f"C'est fait, {nom} a été installé officiellement sur ton PC, Virus.")
                    return
                # 2. Secours si absent de winget : recherche sur Internet, verification du site, telechargement apres accord
                parler(f"{nom} n'est pas dans le catalogue Windows, je le cherche sur Internet, Virus.")
                _module("telechargeur_jarvis").telecharger(nom, True, parler, _demander_oui_non, log, _dossier_bureau)
            except Exception:
                parler(f"Il y a eu un souci pendant la recherche de {nom}, Virus.")
        threading.Thread(target=_install_worker, args=(app_nom,), daemon=True).start()
        return
    if _contient(dem, "dossier", "répertoire", "repertoire", "fichier") and _creer_sur_bureau(dem):
        return

    # --- "relis avec Mistral" (ou avec une IA ajoutee : ChatGPT...) : releve le dernier programme avec cette IA, sans poser de question ---
    ia_voulue = "Mistral" if _contient(dem, "mistral", "mistrale", "mistrâl") else None
    if not ia_voulue:
        try:
            for _i in ct_ias():
                if _sans_accents(_i["nom"]) in _sans_accents(dem):
                    ia_voulue = _i["nom"]
                    break
        except Exception:
            pass
    if ia_voulue and _contient(dem, "reli", "roli", "corrige", "vérifie", "verifie", "demande", "regarde"):
        if _dernier_code.get("code"):
            d = dict(_dernier_code)
            threading.Thread(target=_proposer_relecture, name="relecture-ia", daemon=True,
                             args=(d["nom"], d["demande"], d["code"], d["base"], d["ext"], ia_voulue)).start()
        else:
            parler("Je n'ai pas de programme récent à faire relire, Virus. Demande-moi d'abord d'en écrire un.")
        return

    # --- ecrire du code (modele specialise) ---
    if _contient(dem, "écris", "ecris", "écrit-moi", "code-moi", "développe", "developpe", "génère", "genere", "programme-moi",
                 "crée", "cree", "créer", "creer", "fais-moi", "fais moi", "fabrique") and not _contient(
            dem, "dossier", "répertoire", "repertoire") and _contient(
            dem, "script", "programme", "code", "fonction", "python", "page", "html", "javascript", "powershell", "batch", "c#", "c sharp", "c dièse"):
        threading.Thread(target=_ecrire_code, args=(txt.strip(),), name="codeur", daemon=True).start()
        return

    # --- minuteur ---
    if _contient(dem, "minuteur", "compte à rebours", "compte a rebours", "timer", "chrono"):
        try:
            mm = _module("minuteur_jarvis")
            sec, lib = mm.extraire_duree_minuteur(dem)
            subprocess.Popen([sys.executable, os.path.join(DOSSIER_SCRIPTS, "minuteur_jarvis.py"), str(sec), lib],
                             creationflags=0x08000000)
            parler("Minuteur de %s lancé, Virus." % lib)
        except Exception:
            log("Erreur minuteur :", traceback.format_exc())
            parler("Je n'ai pas réussi à lancer le minuteur, Virus.")
        return

    # --- lancer un jeu ---
    if _contient(dem, "lance", "joue", "démarre", "demarre", "ouvre") and _contient(
            dem, "fortnite", "fort night", "neuroferme", "neuro ferme", "call of duty", "cod ", "le jeu"):
        nom = re.sub(r"^.*?(?:le jeu|joue à|joue a|lance|démarre|demarre|ouvre)\s*(?:le jeu\s*)?", "", dem).strip(" .!?")
        mj = _module("jeux")
        if mj is not None:
            try:
                parler(mj.lancer_jeu(nom or dem))
            except Exception:
                log("Erreur lancement jeu :", traceback.format_exc())
                parler("Je n'ai pas réussi à lancer ce jeu, Virus.")
        else:
            parler("Cette action n'est pas disponible, Virus.")
        return

    # --- controle de Windows (fichiers systeme, disques, protection, erreurs graves) : lecture seule, ne repare rien ---
    if _contient(dem, "vérifi", "verifi", "scan", "analys", "contrôl", "control", "inspect") \
            and _contient(dem, "windows", "système", "systeme") \
            and not _contient(dem, "script", "mise à jour", "mises à jour", "mise a jour", "mises a jour", "update", "météo", "meteo", "antivirus"):
        try:
            _mv = _module("verif_windows")
            if _mv is None:
                raise RuntimeError("module absent")
            _mv.lancer(parler, log)
        except Exception:
            log("Erreur controle Windows :", traceback.format_exc())
            parler("Je n'ai pas réussi à lancer le contrôle de Windows, Virus.")
        return

    # --- temperatures du PC (lecture des capteurs : processeur, carte graphique, disques, carte mere, water cooling) ---
    if _contient(dem, "température", "temperature", "chauffe", "chauffent", "surchauffe") \
            and _contient(dem, "pc", "ordinateur", "machine", "processeur", "cpu", "disque", "carte mère", "carte mere", "water", "liquide",
                          "refroidissement", "ventilat", "composant", "toutes", "partout") \
            and not _contient(dem, "météo", "meteo", "demain", "dehors", "hautmont", "france", "extérieur", "exterieur"):
        try:
            _mc = _module("capteurs_pc")
            if _mc is None:
                raise RuntimeError("module absent")
            if not _mc.est_admin():
                parler("Je lis les capteurs, Virus. Windows va te demander l'autorisation : clique sur oui.")
            parler(_mc.rapport_temperatures())
        except Exception:
            log("Erreur temperatures :", traceback.format_exc())
            parler("Je n'ai pas réussi à lire les températures, Virus.")
        return

    # --- performances du PC : quels jeux il peut faire tourner (estimation d'apres les composants) ---
    if (_contient(dem, "performance", "performances", "perfs", "puissance", "puissant", "limites") and _contient(dem, "pc", "ordinateur", "machine")) \
            or _contient(dem, "quels jeux", "quel jeu", "triple a", "triple à", "double a", "double à") \
            or (_contient(dem, "faire tourner", "tourner sur") and _contient(dem, "jeu", "jeux", "pc", "ordinateur")):
        try:
            _mp = _module("performances_pc")
            if _mp is None:
                raise RuntimeError("module absent")
            parler(_mp.rapport_performances())
        except Exception:
            log("Erreur performances :", traceback.format_exc())
            parler("Je n'ai pas réussi à lire les composants de ton PC, Virus.")
        return
    # --- etat du PC ---
    if _contient(dem, "vram", "mémoire vidéo", "memoire video", "carte graphique", "température", "temperature") and not _contient(dem, "m?t?o", "meteo", "demain", "matin", "soir", "dehors", "hautmont", "france", "semaine"):
        _action("evolution_pro", "verifier_vram_rtx4060", parler)
        return
    if _contient(dem, "diagnostic", "comment va mon pc", "état du pc", "etat du pc", "état de mon pc", "etat de mon pc",
                 "santé du pc", "sante du pc", "charge du processeur", "charge du pc", "mon pc rame", "le pc rame", "ça rame", "ca rame",
                 "utilisation du processeur", "utilisation du cpu", "utilisation de la mémoire", "utilisation de la memoire", "utilisation de la ram", "charge du cpu") \
            or (_contient(dem, "performance", "performances", "perfs", "vitesse") and _contient(dem, "pc", "ordinateur", "machine")):
        try:
            parler(_module("copilote_pc").diagnostic_pc())
        except Exception:
            log("Erreur diagnostic :", traceback.format_exc())
            parler("Je n'ai pas réussi le diagnostic, Virus.")
        return

    # --- scripts : verification et sauvegarde ---
    if _contient(dem, "vérifie mes scripts", "verifie mes scripts", "vérifie tes scripts", "verifie tes scripts", "scripts python"):
        _action("modes_avances", "mode_developpeur", dem, parler)
        return
    if _contient(dem, "sauvegarde") and _contient(dem, "script", "jarvis", NOM_IA.lower(), "travail"):
        _action("modes_avances", "mode_mission_projet", parler)
        return

    # --- recherche A L'INTERIEUR des fichiers ---
    if _contient(dem, "dans mes fichiers", "dans le contenu", "par contenu", "qui contiennent", "qui contient", "contenant"):
        _action("evolution_pro", "rechercher_par_contenu_sqlite", dem, parler)
        return

    # --- ecran, souris, fichiers, memoire ---
    if "clic droit" in dem and "bureau" in dem:
        try:
            import pyautogui
            with _verrou_actions:
                pyautogui.hotkey("win", "d")
                time.sleep(0.3)
                pyautogui.rightClick()
            parler("Clic droit sur le bureau.")
        except Exception:
            log("Erreur clic droit :", traceback.format_exc())
            parler("Je n'ai pas réussi cette action, Virus.")
        return
    if _contient(dem, "clique", "cliquer", "clic") and "droit" not in dem:
        cible = re.sub(r"^.*?(?:clique sur|cliquer sur|clique|cliquer|clic sur|clic)\s*", "", dem).strip(" .!?")
        if cible:
            _action("agent_bureau", "cliquer_visuel", cible, parler)
        else:
            try:
                import pyautogui
                pyautogui.click()
                parler("Cliqué.")
            except Exception:
                parler("Je n'ai pas réussi cette action, Virus.")
        return
    if _contient(dem, "composant", "configuration", "caractéristique", "caracteristique", "carte graphique", "processeur") and _contient(dem, "pc", "ordinateur", "machine") and not _contient(dem, "clé", "cle ", "gemini", "jarvis", "réglage", "reglage"):
        # Composants reels de CE PC (Windows), sans passer par l'IA.
        _ps = ("$ErrorActionPreference='SilentlyContinue';"
               "'CPU='+((Get-CimInstance Win32_Processor|Select-Object -First 1).Name);"
               "'RAM='+[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB);"
               "'GPU='+((Get-CimInstance Win32_VideoController|ForEach-Object{$_.Name}) -join ' / ');"
               "'DISQUE='+((Get-CimInstance Win32_DiskDrive|ForEach-Object{$_.Model+' '+[math]::Round($_.Size/1GB)+' Go'}) -join ' / ');"
               "'MHZ='+((Get-CimInstance Win32_Processor|Select-Object -First 1).MaxClockSpeed);"
               "'CARTEMERE='+((Get-CimInstance Win32_BaseBoard|Select-Object -First 1)|ForEach-Object{$_.Manufacturer+' '+$_.Product});"
               "'DISQUES='+((Get-PhysicalDisk|ForEach-Object{[string]$_.MediaType+'/'+[string]$_.BusType+'/'+[string]$_.Size}) -join ' ; ');"
               "'WIN='+((Get-CimInstance Win32_OperatingSystem).Caption)")
        _inf = {}
        try:
            import subprocess
            _sortie = subprocess.check_output(["powershell", "-NoProfile", "-Command", _ps],
                                              creationflags=0x08000000, timeout=20).decode("utf-8", errors="ignore")
            for _l in _sortie.splitlines():
                if "=" in _l:
                    _k, _v = _l.split("=", 1)
                    _inf[_k.strip()] = _v.strip()
        except Exception:
            pass
        try:
            import ctypes
            _inf["ECRANS"] = str(int(ctypes.windll.user32.GetSystemMetrics(80)))
        except Exception:
            pass
        if _inf:
            _txt = "Voici les composants de ce PC, " + NOM_USER + ". "
            if _inf.get("CPU"):
                try:
                    _cpu_dit = _module("performances_pc").dire_cpu(_inf["CPU"], _inf.get("MHZ"))
                except Exception:
                    _cpu_dit = _inf["CPU"]
                _txt += "Processeur : " + _cpu_dit + ". "
            if _inf.get("CARTEMERE"):
                try:
                    _txt += "Carte mère : " + _module("performances_pc").dire_carte_mere(_inf["CARTEMERE"]) + ". "
                except Exception:
                    pass
            if _inf.get("RAM"): _txt += "Mémoire : " + _inf["RAM"] + " Go. "
            if _inf.get("GPU"):
                try:
                    _txt += "Carte graphique : " + _module("performances_pc").dire_gpu(_inf["GPU"]) + ". "
                except Exception:
                    _txt += "Carte graphique : " + _inf["GPU"] + ". "
            if _inf.get("DISQUE"):
                _veut_ref = _contient(dem, "référence", "reference", "modèle", "modele", "marque")
                _dd = ""
                if not _veut_ref:
                    try:
                        _dd = _module("performances_pc").dire_disques(_inf.get("DISQUES", ""))
                    except Exception:
                        _dd = ""
                _txt += ("Disques : " + _dd + ". ") if _dd else ("Disque : " + _inf["DISQUE"] + ". ")
            if _inf.get("WIN"): _txt += "Système : " + _inf["WIN"] + ". "
            if _inf.get("ECRANS"): _txt += "Tu as " + _inf["ECRANS"] + (" écran." if _inf["ECRANS"] == "1" else " écrans.")
            parler(_txt)
        else:
            parler("Je n'arrive pas à lire les composants de ce PC, " + NOM_USER + ".")
        return
    if re.search(r"\b(lis|lire|lit|lisez|relis|relire)\b", dem) and _contient(dem, "voix haute", "haute voix", "histoire", "texte", "résumé", "resume", "ci dessus", "ci-dessus", "ce que tu as écrit", "ce que tu viens d'écrire") and not _contient(dem, "mail", "fichier", "page", "document", "article", "écran", "ecran", "message", "dossier"):
        _t_long = _dernier_texte_long()
        if _t_long and _lire_a_voix_haute(_t_long):
            return
        parler("Je n'ai pas de texte à lire pour le moment, " + NOM_USER + ". Demande-moi d'abord une histoire ou un résumé.")
        return
    _mv = re.search(r"\b(?:ma ville (?:est|c'est)|j'habite (?:à|a|au|en|dans))\s+(?:la ville de\s+|le\s+|la\s+)?([a-zà-ÿ' -]{2,40})$", dem.strip(" .!?"), re.I)
    if _mv:
        # La personne dit sa ville : on la range dans reglages_assistant.json (sans toucher au reste).
        _vn = " ".join(w.capitalize() if "-" not in w else "-".join(p.capitalize() for p in w.split("-")) for w in _mv.group(1).strip(" -'").split())
        try:
            import json as _js
            _fr = os.path.join(os.path.dirname(LOG_FILE), "reglages_assistant.json")
            try:
                with open(_fr, encoding="utf-8") as _f:
                    _dr = _js.load(_f)
                if not isinstance(_dr, dict):
                    _dr = {}
            except Exception:
                _dr = {}
            _dr["ville"] = _vn
            with open(_fr, "w", encoding="utf-8") as _f:
                _js.dump(_dr, _f, ensure_ascii=False, indent=2)
            parler("C'est noté, ta ville est " + _vn + ", " + NOM_USER + ".")
        except Exception:
            parler("Je n'ai pas réussi à noter ta ville, " + NOM_USER + ".")
        return
    if _contient(dem, "combien") and _contient(dem, "écran", "ecran", "moniteur"):
        # Nombre reel d'ecrans de CE PC (Windows), sans passer par l'IA.
        try:
            import ctypes
            _nb = int(ctypes.windll.user32.GetSystemMetrics(80))
        except Exception:
            _nb = 0
        if _nb > 0:
            parler("Ce PC a " + str(_nb) + (" écrans" if _nb > 1 else " écran") + ", " + NOM_USER + ".")
        else:
            parler("Je n'arrive pas à compter les écrans de ce PC, " + NOM_USER + ".")
        return
    if _contient(dem, "regarde", "vois", "écran", "ecran", "fenêtre", "fenetre") and not _contient(dem, "ferme", "ouvre", "fais", "j'ai", "j ai", "n'ai", "n ai", "que deux", "que 2"):
        if "écran" in dem or "ecran" in dem:
            if _contient(dem, "gauche", "droite") and _contient(dem, "envoie", "déplace", "deplace", "mets", "met "):
                _action("super_jarvis", "gerer_5_ecrans", dem, parler)
                return
        _action("agent_bureau", "decrire_ecran", dem, parler)
        return
    if _contient(dem, "trouve", "cherche", "retrouve", "localise") and _contient(dem, "fichier", "dossier", "vidéo", "video", "image", "sur mon pc"):
        _action("super_jarvis", "rechercher_fichier_pc", dem, parler)
        return
    if _contient(dem, "projet vidéo", "projet video", "scénario", "scenario") and _contient(dem, "prépare", "prepare", "crée", "cree", "fais"):
        _action("super_jarvis", "preparer_projet_video", dem, parler)
        return
    if any(dem.startswith(x) for x in ("retiens que ", "retiens ", "apprends que ")):
        fait = re.sub(r"^(?:retiens que|retiens|apprends que)\s+", "", dem).strip(" .!?")
        if _action("memoire_evolutive", "apprendre_fait", fait):
            parler("C'est retenu.")
        return
    if _contient(dem, "ouvre", "ouvrir", "lance", "lancer", "démarre", "demarre") and not _contient(dem, "ferme", "fermer"):
        if _commande_ouvrir_programme(dem):
            return
        try:
            _ms2 = _module("sources_jarvis")
            if _ms2 is not None and _ms2.ouvrir_site_direct(dem, parler, log):
                return
        except Exception:
            log("Erreur page directe :", traceback.format_exc())
    if _contient(dem, "crée", "cree", "crémoi", "cremoi", "crémoit", "fabrique", "génère", "genere", "fais-moi", "fais moi") and _contient(dem, ".exe", "exécutable", "executable", "logiciel", "application", "programme") and not _contient(dem, "ouvre", "lance", "ferme"):
        log("Creation d'un logiciel demandee :", dem)
        _action("createur_code", "creer_fichier_bureau", dem, parler)
        return
    if _contient(dem, "fais ", "crée", "cree", "ferme ", "ouvre ", "lance ", "écris", "ecris"):
        _action("agent_bureau", "executer_mission", dem, parler)
        return


    # --- sinon : on discute ---
    _discussion_libre(dem)


# ----------------------------------------------------------------------------
# PROGRAMME PRINCIPAL
# ----------------------------------------------------------------------------
class _ChangerMicro(Exception):
    pass


def _candidats_micro():
    """Entrees micro utilisables, casque / micro d'abord, sans 'entree ligne' ni 'mixage stereo'."""
    try:
        infos = sd.query_devices()
        defaut = sd.default.device[0]
        api = infos[defaut]["hostapi"] if isinstance(defaut, int) and defaut >= 0 else None
        res, vus = [], set()
        for i, d in enumerate(infos):
            if d["max_input_channels"] < 1 or (api is not None and d["hostapi"] != api):
                continue
            n = d["name"].lower()
            if any(m in n for m in ("mixage", "stereo mix", "ligne", "line", "loopback", "sortie", "output", "mapper", "mappeur", "pilote de capture", "primary")):
                continue
            if n[:25] in vus:
                continue
            vus.add(n[:25])
            res.append(i)
        pref = ("casque", "headset", "headphone", "xbox", "micro", "mic")
        res.sort(key=lambda i: 2 if any(m in infos[i]["name"].lower() for m in ("webcam", "camera", "caméra", "cam ")) else (0 if any(m in infos[i]["name"].lower() for m in pref) else 1))
        return res
    except Exception:
        return []


def _fermer_vieux_avatars():
    """Ferme les avatars restes ouverts (autre Jarvis, clé USB, lancement precedent) : deux avatars l'un sur l'autre font trembler l'image."""
    try:
        nom = os.path.basename(AVATAR_SCRIPT).replace("'", "''")
        cmd = ("$n=0; Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' -and $_.ProcessId -ne %d } | "
               "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }; Write-Output $n") % (nom, os.getpid())
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                           creationflags=0x08000000, timeout=20)
        n = (r.stdout or "").strip()
        log("Avatar : anciens avatars fermes avant le lancement :", n or "0")
        if n and n != "0":
            time.sleep(1.0)
    except Exception as e:
        log("Avatar : nettoyage des anciens avatars impossible :", e)


def lancer_avatar():
    try:
        if not os.path.exists(AVATAR_PYTHON):
            log("Avatar : Python introuvable :", AVATAR_PYTHON)
            return
        _fermer_vieux_avatars()
        subprocess.Popen([AVATAR_PYTHON, AVATAR_SCRIPT, str(os.getpid())], creationflags=0x08000000)   # le PID lie l'avatar a Jarvis
        log("Avatar : lancement demande")
    except Exception as e:
        log("Avatar : lancement impossible :", e)


def _nettoyer_dossier_avatar():
    try:
        for nom in os.listdir(DOSSIER_AVATAR):
            if (nom.startswith("audio_") and nom.endswith((".mp3", ".tmp"))) or nom.startswith("tmp_gen_"):
                _suppr(os.path.join(DOSSIER_AVATAR, nom))
        ecrire_atomique(LECTURE_FILE, "")
    except Exception:
        pass


# ----------------------------------------------------------------------------
# MODE AUTOMATIQUE : si Unity est ouvert, LM Studio passe sur le processeur
# (la carte graphique reste libre pour Unity) ; quand Unity se ferme, il revient sur la carte.
# ----------------------------------------------------------------------------
lm_changement = False


def _unity_ouvert():
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Unity.exe", "/NH"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=0x08000000, timeout=15)
        return "unity.exe" in r.stdout.lower()
    except Exception:
        return False


def _recharger_lm(sur_carte):
    global lm_changement, LM_MODEL, _mode_leger
    lm_changement = True
    try:
        mode = "max" if sur_carte else "off"
        base = LM_MODEL_BASE[0] or LM_MODEL
        cible = base
        if not sur_carte:                       # Unity ouvert : version legere de la voix et du modele
            leger = _modele_leger()
            if leger:
                cible = leger
            _mode_leger = True
            threading.Thread(target=_stt_leger_obtenir, name="stt-leger", daemon=True).start()
        else:
            _mode_leger = False
        log("LM Studio : rechargement du modele", cible, "(carte graphique :", "oui" if sur_carte else "non", ")")
        subprocess.run("lms unload --all", shell=True, creationflags=0x08000000, timeout=90)
        r = subprocess.run("lms load %s -y --identifier %s --gpu %s --context-length 4096" % (cible, cible, mode),
                           shell=True, creationflags=0x08000000, timeout=180)
        if r.returncode != 0 and cible != base:
            log("Modele leger impossible a charger, je remets le modele normal")
            cible = base
            subprocess.run("lms load %s -y --identifier %s --gpu %s --context-length 4096" % (cible, cible, mode),
                           shell=True, creationflags=0x08000000, timeout=180)
        LM_MODEL = cible
        log("LM Studio : rechargement termine")
    except Exception:
        log("LM Studio : rechargement impossible :", traceback.format_exc())
    finally:
        lm_changement = False


def _surveiller_unity():
    sur_carte = True          # le lanceur charge le modele sur la carte graphique
    absent_depuis = None
    while True:
        time.sleep(10)
        ouvert = _unity_ouvert()
        if ouvert and sur_carte:
            parler("Unity est ouvert, je passe en mode léger.")
            _recharger_lm(False)
            sur_carte, absent_depuis = False, None
            parler("C'est prêt.")
        elif not ouvert and not sur_carte:
            if absent_depuis is None:
                absent_depuis = time.time()
            elif time.time() - absent_depuis > 40:
                _recharger_lm(True)
                sur_carte, absent_depuis = True, None
                parler("Unity est fermé, je repasse en mode rapide.")
        else:
            absent_depuis = None


# ----------------------------------------------------------------------------
# SURVEILLANCE DE LA MUSIQUE : si YouTube la met en pause tout seul ("Continuer a regarder ?"),
# Jarvis la relance. Une pause voulue (voix, clavier, souris) est respectee.
# ----------------------------------------------------------------------------
_pause_voulue = False


def _inactivite_ms():
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    info = LII()
    info.cbSize = ctypes.sizeof(LII)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return ctypes.windll.kernel32.GetTickCount() - info.dwTime


async def _etats_media():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MM
    mgr = await MM.request_async()
    etats = []
    for se in list(mgr.get_sessions()):
        try:
            etats.append(int(se.get_playback_info().playback_status))   # 4 = lecture, 5 = pause
        except Exception:
            pass
    return etats


def _surveiller_musique():
    global _pause_voulue
    boucle = asyncio.new_event_loop()
    etait_en_lecture = False
    pause_manuelle = True      # tant qu'on n'a pas VU la musique jouer, on ne relance rien
    essais = 0
    t_essai = 0.0
    while True:
        time.sleep(1.5)
        try:
            etats = boucle.run_until_complete(_etats_media())
        except Exception:
            continue
        joue = 4 in etats
        en_pause = (5 in etats) and not joue
        if joue:
            etait_en_lecture, pause_manuelle, essais = True, False, 0
            _pause_voulue = False
            continue
        if not en_pause:
            etait_en_lecture = False
            continue
        if etait_en_lecture:
            # la lecture vient de s'arreter : voulue (voix / clic / clavier) ou pas ?
            etait_en_lecture = False
            pause_manuelle = _pause_voulue or _inactivite_ms() < 4000
            log("Musique en pause :", "voulue (respectee)" if pause_manuelle else "NON voulue, je relance")
        if pause_manuelle or _pause_voulue:
            continue
        if essais < 3 and time.time() - t_essai > 4.0:
            essais += 1
            t_essai = time.time()
            _touche_media(0xB3)
            log("Musique relancee automatiquement (essai %d)" % essais)


def _surveiller_touche_stop():
    """Pendant que Jarvis parle, il n'ecoute pas (sinon il s'entendrait lui-meme). La touche Echap l'arrete tout de suite."""
    precedent = False
    while True:
        try:
            time.sleep(0.05)
            appuyee = bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)
            if appuyee and not precedent and en_parole:
                log("Voix arretee avec la touche Echap")
                arreter_voix()
            precedent = appuyee
        except Exception:
            time.sleep(1.0)


_RACINE_INSTALL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _noter_lanceur():
    """Retient le fichier .bat qui a lance l'assistant (le veilleur s'en sert pour le rallumer a la voix)."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % os.getppid()],
                           capture_output=True, text=True, creationflags=0x08000000, timeout=20)
        m = re.search(r'[A-Za-z]:\\[^"<>|*?]*?\.(?:bat|cmd)', r.stdout or "", flags=re.I)
        if m and os.path.isfile(m.group(0)):
            with open(os.path.join(_RACINE_INSTALL, "lanceur_jarvis.txt"), "w", encoding="utf-8") as f:
                f.write(m.group(0))
            log("Veilleur : lanceur note :", m.group(0))
    except Exception as e:
        log("Veilleur : lanceur non note :", e)


def _lancer_veilleur():
    """Lance (une seule fois) le petit programme qui ecoute 'Jarvis, allume-toi' quand l'assistant est eteint."""
    try:
        chemin = os.path.join(os.path.dirname(os.path.abspath(__file__)), "veilleur_jarvis.py")
        if not os.path.isfile(chemin):
            return
        try:                                # un veilleur plus ancien est ferme : c'est toujours la derniere version qui veille
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*veilleur_jarvis*' -and $_.ProcessId -ne %d } | "
                            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" % os.getpid()],
                           creationflags=0x08000000, timeout=20, capture_output=True)
            time.sleep(0.5)
        except Exception:
            pass
        pw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        subprocess.Popen([pw if os.path.isfile(pw) else sys.executable, chemin], cwd=os.path.dirname(chemin),
                         creationflags=0x08 | 0x200 | 0x08000000, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("Veilleur : lance (il ne fait rien tant que l'assistant tourne)")
    except Exception as e:
        log("Veilleur : lancement impossible :", e)


def main():
    _preparer_journal()
    log("=== Demarrage de Jarvis (Python %s) ===" % sys.version.split()[0])
    _maj_etat_ia("repos")
    _nettoyer_dossier_avatar()
    threading.Thread(target=_noter_lanceur, name="note-lanceur", daemon=True).start()
    threading.Thread(target=_lancer_veilleur, name="veilleur", daemon=True).start()
    try:
        with open(_fichier_veille_maj(), encoding="utf-8") as _f:
            if _f.read().strip() == "oui":
                _demarrer_veille_maj()
    except Exception:
        pass
    try:                                    # sauvegarde automatique vers D: (en arriere-plan, sans rien supprimer)
        _sa = _module("sauvegarde_auto")
        if _sa:
            _sa.demarrer_en_fond(log)
    except Exception:
        log("Sauvegarde automatique : erreur", traceback.format_exc())

    threading.Thread(target=_surveiller_touche_stop, name="touche-stop", daemon=True).start()
    # La voix demarre AVANT le chargement du micro : ainsi on voit tout de suite si elle echoue.
    threading.Thread(target=_preparateur, name="voix-preparateur", daemon=True).start()
    threading.Thread(target=_lecteur, name="voix-lecteur", daemon=True).start()
    lancer_avatar()
    threading.Thread(target=choisir_modele_lm, name="choix-modele", daemon=True).start()
    threading.Thread(target=_surveiller_musique, name="surveille-musique", daemon=True).start()
    _vg = _module("vigie_ecrans")
    if _vg is not None:
        _vg.demarrer_vigie_ecrans(parler)
        log("Vigie des erreurs Windows : active")
    _ma = _module("modes_avances")
    if _ma is not None:
        _ma.demarrer_sentinelle(parler)
        log("Sentinelle (temperature carte graphique, disque C) : active")
    _sp = _module("surveillance_pc")
    if _sp is not None:
        _sp.demarrer(parler, log)
    threading.Thread(target=_surveiller_films, name="surveille-films", daemon=True).start()
    _mt = _module("alerte_telechargement")
    if _mt is not None:
        try:
            _mt.demarrer(lambda t: parler(t, force=bool(_silence.get("sommeil"))), log, _silence, os.path.dirname(LOG_FILE))
        except Exception:
            log("Alerte telechargement : demarrage impossible", traceback.format_exc())
    if os.environ.get("JARVIS_AUTO_GPU") == "1":
        threading.Thread(target=_surveiller_unity, name="surveille-unity", daemon=True).start()
        threading.Thread(target=_surveiller_discord, name="surveille-discord", daemon=True).start()

    try:
        log("Ecoute : chargement de NVIDIA Parakeet-TDT-0.6B-v3 (FR/EN ultra-rapide)...")
        _wh_secours = WhisperModel("small", device="cpu", compute_type="int8")
        stt = _ParakeetSTT(fallback_whisper=_wh_secours)
        log("Ecoute : Parakeet-TDT-0.6B-v3 pret !")
    except Exception as e_pk:
        log("Ecoute : Parakeet indisponible, retour sur Whisper medium :", e_pk)
        try:
            stt = WhisperModel("medium", device="cpu", compute_type="int8")
        except Exception:
            stt = WhisperModel("small", device="cpu", compute_type="int8")

    t0 = time.time()
    while not (voix_prete.is_set() and mixer_pret.is_set()) and time.time() - t0 < 10:
        time.sleep(0.1)
    if voix_prete.is_set() and mixer_pret.is_set():
        winsound.Beep(880, 180)
        parler("Jarvis en ligne, Virus.")
    else:
        log("ATTENTION : la voix n'a pas demarre (voir les erreurs ci-dessus).")
        winsound.Beep(300, 700)

    FS, BLOC, SEUIL_VOIX = 16000, 512, 0.010
    GAIN_MICRO = 3.0   # amplification logicielle : le micro du casque Xbox est tres faible
    try:
        log("Micro : peripherique par defaut =", sd.query_devices(kind="input")["name"])
    except Exception as e:
        log("Micro : peripherique introuvable :", e)
    try:
        log("Micro : entrees trouvees (la 1re est choisie, les webcams passent en dernier) :", " | ".join(sd.query_devices(i)["name"] for i in _candidats_micro()))
    except Exception:
        pass
    niveau_max, t_niveau = 0.0, time.time()
    fond_bruit, seuil_eff = 0.0, SEUIL_VOIX   # le seuil de voix s'adapte au bruit de la piece (plus d'ecoute continue)
    pre_buf, audio_buf, en_enreg, sil = deque(maxlen=18), [], False, 0
    etait_en_parole = False
    ignore_jusqua = 0.0
    micro_coupe, essais_micro = False, 0
    rang_micro, voix_entendue, periph, periph_log = 0, False, None, None
    essais_sans_son = 0      # nombre de micros essayes sans rien entendre (on s'arrete apres un tour complet)
    while True:        # si le micro se deconnecte (casque debranche), on attend son retour au lieu de s'arreter
        try:
            cands = _candidats_micro()
            periph = cands[rang_micro % len(cands)] if cands else None
            if periph != periph_log:
                periph_log = periph
                try:
                    log("Micro : j'utilise", sd.query_devices(periph)["name"] if periph is not None else "le peripherique par defaut")
                    if periph is not None:
                        with open(os.path.join(_RACINE_INSTALL, "micro_jarvis.txt"), "w", encoding="utf-8") as _fm:
                            _fm.write(sd.query_devices(periph)["name"])
                except Exception:
                    pass
            with sd.InputStream(samplerate=FS, channels=1, dtype="float32", blocksize=BLOC, device=periph) as stream:
                if micro_coupe:
                    micro_coupe, essais_micro = False, 0
                    log("Micro : de retour")
                    try:
                        parler("Le micro est de retour, Virus.")
                    except Exception:
                        pass
                while True:
                    data, _ = stream.read(BLOC)
                    if en_parole and len(audio_buf) >= 14:
                        # Coupe l'enregistrement au bout de ~0.9s pendant qu'il parle pour transcrire vite le mot "Stop"
                        sil = max(sil, 99)
                    if etait_en_parole:
                        # Jarvis vient de finir de parler : on repart de zero pour ne pas ecouter sa propre voix
                        etait_en_parole = False
                        pre_buf.clear()
                        audio_buf, en_enreg, sil = [], False, 0
                        ignore_jusqua = time.time() + 0.35
                    if time.time() < ignore_jusqua:
                        continue
                    chunk = np.clip(data[:, 0] * GAIN_MICRO, -1.0, 1.0)
                    niveau = float(np.sqrt(np.mean(chunk ** 2)))
                    niveau_max = max(niveau_max, niveau)
                    if fond_bruit == 0.0 or niveau < fond_bruit:
                        fond_bruit += (niveau - fond_bruit) * 0.2
                    else:
                        fond_bruit += (niveau - fond_bruit) * 0.002
                    seuil_eff = min(0.15, max(0.05, fond_bruit * 3.0))   # chuchotements d'une autre piece : ignores
                    if time.time() - t_niveau > 30:
                        log("Micro : niveau max sur 30 s = %.3f (seuil %.3f, bruit de fond %.3f, gain %.1f)" % (niveau_max, seuil_eff, fond_bruit, GAIN_MICRO))
                        # micro trop faible (autre PC, autre casque) : on monte le gain tout seul, jusqu'a 12
                        if niveau_max < SEUIL_VOIX and not en_enreg and GAIN_MICRO < 12.0:
                            GAIN_MICRO = min(12.0, GAIN_MICRO * 1.8)
                            log("Micro : trop faible, gain monte a %.1f" % GAIN_MICRO)
                        # micro qui sature (gain trop haut) : on le redescend
                        if niveau_max > 0.9 and GAIN_MICRO > 2.0:
                            GAIN_MICRO = max(2.0, GAIN_MICRO / 1.8)
                            log("Micro : sature, gain baisse a %.1f" % GAIN_MICRO)
                        # rien d'entendu depuis le debut : on essaie le micro suivant (casque, puis les autres)
                        if not voix_entendue and niveau_max < 0.004 and len(cands) > 1 and not en_enreg:
                            essais_sans_son += 1
                            if essais_sans_son < len(cands):
                                rang_micro += 1
                                log("Micro : aucun son, j'essaie le suivant")
                                niveau_max, t_niveau = 0.0, time.time()     # sans ca : boucle infinie, le chrono restait depasse
                                raise _ChangerMicro()
                            if essais_sans_son == len(cands):
                                rang_micro = 0
                                log("Micro : aucun son sur aucun micro, je reviens au 1er et j'arrete de changer (parle-lui pour tester)")
                                niveau_max, t_niveau = 0.0, time.time()
                                raise _ChangerMicro()
                        niveau_max, t_niveau = 0.0, time.time()
                    if niveau > seuil_eff and len(audio_buf) <= 450:
                        if not en_enreg:
                            en_enreg, audio_buf = True, list(pre_buf)
                            log("Micro : voix detectee")
                            voix_entendue = True
                            _maj_etat_ia("ecoute")
                        audio_buf.append(chunk)
                        sil = 0
                    elif en_enreg:
                        audio_buf.append(chunk)
                        sil += 1
                        if sil >= 18:
                            en_enreg = False
                            # trop faible = voix lointaine ou bruit : on ne le transcrit meme pas (ta voix proche monte bien plus haut)
                            if len(audio_buf) >= 3 and float(np.max(np.abs(np.concatenate(audio_buf)))) >= 0.15:
                                t_stt = time.time()
                                moteur_stt = (_stt_leger["obj"] if (_mode_leger and _stt_leger["obj"] is not None) else stt)
                                _audio_ordre = np.concatenate(audio_buf).copy()          # gardee pour la verification de la voix
                                segs, _ = moteur_stt.transcribe(_audio_ordre, language="fr", beam_size=1,
                                                         condition_on_previous_text=False,
                                                         initial_prompt=NOM_IA + ", " + NOM_USER + ", mets de la musique, baisse le volume de Chrome, je veux discuter.")
                                segs = list(segs)
                                # on ne garde que ce que le logiciel a compris avec assez de certitude (sinon c'est du bruit)
                                _sures = [s for s in segs if getattr(s, "no_speech_prob", 0.0) < 0.6 and getattr(s, "avg_logprob", 0.0) > -1.0]
                                if len(_sures) < len(segs):
                                    log("Entendu : doute, je n'interprete pas :", " ".join(s.text for s in segs).strip())
                                txt = " ".join(s.text for s in _sures).strip()
                                # mots anglais inventes par le micro (le logiciel ecoute en francais : "Yeah", "Okay"...) : on jette
                                _ang = {"yeah","yes","yep","okay","ok","no","nope","thank","thanks","you","wait","sure","see","but","so","the","and","it","is","that","this","what","well","right","oh","uh","um","hmm","hey","hi","hello","bye","we","i","he","she","they","do","did","all","know","there","here","just","like","she","put","in","a","to","of","on","for","with","same","thing","talk","little","bit","there's","that's","it's","i'm","don't","can't"}
                                _mt = re.findall(r"[a-z']+", txt.lower())
                                if txt and _mt and len(_mt) == len(re.findall(r"[\w']+", txt.lower())) and sum(1 for m in _mt if m in _ang) * 2 >= len(_mt) and not re.search(r"jarvis|stop|pause|play", txt.lower()):
                                    log("Entendu : mots anglais ignores (bruit du micro) :", txt)
                                    txt = ""
                                log("Transcription en %.1f s" % (time.time() - t_stt))
                                _mots_t = re.findall(r"\w+", txt.lower())
                                if re.search(r"(partager cette vid|abonner|sous-titr|merci d'avoir regard|abonnez)", txt.lower()):
                                    log("Entendu : phrase parasite ignoree (hallucination du micro) :", txt)
                                    txt = ""
                                    _mots_t = []
                                if len(_mots_t) >= 8 and len(set(_mots_t)) < len(_mots_t) // 3:
                                    log("Entendu : boucle ignoree")
                                    txt = ""
                                if (len(txt) >= 3 or re.fullmatch(r"(?:[1-9]|un|deux|trois|oui|ouais|ouai|wouais|yes|ok|okay|non|nan|nope)", txt.lower().strip(" .!?"))) and not any(h in txt.lower() for h in ("sous-titre", "amara", "merci.")):
                                    log("Entendu :", txt)
                                    threading.Thread(target=_traiter_micro, args=(txt, _audio_ordre), daemon=True).start()
                            audio_buf = []
                            if not en_parole:
                                _maj_etat_ia("repos")
                    else:
                        pre_buf.append(chunk)

        except _ChangerMicro:
            pre_buf.clear()
            audio_buf, en_enreg, sil = [], False, 0
            continue
        except Exception as e:
            if not ("PortAudio" in type(e).__name__ or isinstance(e, OSError)):
                log("ERREUR dans la boucle du micro (je continue) :", traceback.format_exc())      # autre panne : pas de fausse alerte micro
                pre_buf.clear()
                audio_buf, en_enreg, sil = [], False, 0
                time.sleep(1)
                continue
            essais_micro += 1
            if not micro_coupe:
                micro_coupe = True
                log("Micro : coupure (%s). J'attends son retour." % str(e)[:120])
                try:
                    parler("Le micro s'est déconnecté, Virus. J'attends qu'il revienne.")
                except Exception:
                    pass
            elif essais_micro % 12 == 0:
                log("Micro : toujours absent (%d essais)" % essais_micro)
            pre_buf.clear()
            audio_buf, en_enreg, sil = [], False, 0
            time.sleep(5)
            try:        # PortAudio garde en memoire l'ancienne liste de peripheriques : on la relit
                sd._terminate()
                sd._initialize()
            except Exception:
                pass

if __name__ == "__main__":
    # Fenetre d'installation (Oui / Non / code VIP) au premier demarrage, puis pont avec la fenetre d'ecriture.
    # Si quoi que ce soit echoue, Jarvis demarre quand meme comme avant.
    try:
        _ici = os.path.dirname(os.path.abspath(__file__))
        _install = os.path.dirname(_ici)
        _vip = os.path.join(_ici, "vip")
        if os.path.isdir(_vip):
            if _vip not in sys.path:
                sys.path.insert(0, _vip)
            import vip_demarrage
            vip_demarrage.premiere_installation(_install, log)
            import vip_pont
            vip_pont.brancher(sys.modules[__name__], _install)
    except Exception:
        log("VIP / chat : erreur ignoree :", traceback.format_exc())
    # Telephone, ordres du PC, entretien et dossiers partages : chacun est isole, une erreur ne bloque pas Jarvis.
    try:
        import relais_telephone
        import vip_pont as _vp
        relais_telephone.demarrer(_install, _vp.ENTRANT, _vp.SORTANT, log)
    except Exception as _e3:
        log("Telephone : ignore :", _e3)
    try:
        import ordres_telephone
        ordres_telephone.brancher(sys.modules[__name__], _install)
    except Exception as _e4:
        log("Ordres telephone : ignore :", _e4)
    try:
        import entretien_pc
        entretien_pc.brancher(sys.modules[__name__], _install)
    except Exception as _e5:
        log("Entretien PC : ignore :", _e5)
    try:
        import partage_fichiers
        partage_fichiers.demarrer_auto(_install, log)
    except Exception as _e6:
        log("Partage : ignore :", _e6)
    # Orchestre multi-agents (memoire, securite, analyse) : seulement les phrases qui commencent par "mission".
    # Isole : s'il manque le dossier orchestre_dev (ex. autre PC) ou en cas d'erreur, Jarvis demarre quand meme.
    try:
        _orch = os.path.join(_ici, 'orchestre_dev')
        if os.path.isdir(_orch):
            if _orch not in sys.path:
                sys.path.append(_orch)
            import branchement_test as _bt
            _bt.brancher(sys.modules[__name__], _orch, fichier_conv=os.path.join(_install, 'historique_conversations.json'))
    except Exception as _e7:
        log("Orchestre : ignore :", _e7)
    try:
        import visage as _vs
        if _vs.actif():
            _vs.gardien(log).demarrer()
            log("Visage : controle actif (camera surveillee, ordres du micro seulement).")
    except Exception as _e8:
        log("Visage : ignore :", _e8)
    try:
        main()
    except Exception:
        log("ERREUR FATALE :", traceback.format_exc())
        raise


