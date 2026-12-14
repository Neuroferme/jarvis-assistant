import os, io, re, time, shutil, base64, py_compile, subprocess, threading, requests, pyautogui
from PIL import ImageGrab

BUREAU = r"{{DESKTOP}}"
SCRIPTS_DIR = r"{{INSTALL}}\scripts"
BACKUP_DIR = r"{{BACKUP}}"

def demarrer_sentinelle(parler):
    def boucle():
        derniere_alerte = 0
        while True:
            time.sleep(60)
            if time.time() - derniere_alerte < 900:
                continue
            try:
                g = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                    creationflags=0x08000000
                ).decode().strip()
                if int(g) >= 84:
                    parler(f"Alerte sentinelle Virus : ta carte graphique est à {g} degrés.")
                    derniere_alerte = time.time()
                    continue
                libre_c = shutil.disk_usage("C:\\").free // (1024 ** 3)
                if libre_c < 10:
                    parler(f"Alerte sentinelle Virus : il ne reste plus que {libre_c} giga libres sur le disque C.")
                    derniere_alerte = time.time()
            except Exception:
                pass
    threading.Thread(target=boucle, daemon=True).start()

def mode_copilote(demande, parler):
    parler("J'observe ce que tu fais sur ton écran, Virus.")
    try:
        x, y = pyautogui.position()
        img = ImageGrab.grab(all_screens=True)
        w, h = img.size
        left = max(0, min(x - 960, w - 1920))
        top = max(0, min(y - 540, h - 1080))
        zone = img.crop((left, top, min(w, left + 1920), min(h, top + 1080)))
        zone.thumbnail((1280, 720))
        buf = io.BytesIO()
        zone.save(buf, format="JPEG", quality=75)
        b64 = base64.b64encode(buf.getvalue()).decode()

        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 130,
            "temperature": 0.5,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Tu es Jarvis, le copilote de Virus sur Windows 11. Observe ce qu'il fait sur cet écran et réponds à sa demande : '{demande}'. Sois direct, utile, en 2 phrases courtes maximum, sans emoji. /no_think"},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
                ]
            }]
        }, timeout=35).json()["choices"][0]["message"]["content"]
        parler(r)
    except Exception:
        parler("Je n'ai pas pu analyser l'écran, vérifie qu'un modèle avec vision est chargé dans LM Studio.")

def mode_organisation(parler):
    categories = {
        "Images": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"),
        "Videos": (".mp4", ".mkv", ".avi", ".mov", ".webm"),
        "Documents": (".pdf", ".doc", ".docx", ".txt", ".xlsx", ".csv"),
        "Logiciels_Scripts": (".py", ".exe", ".bat", ".ps1", ".html", ".js"),
        "Archives": (".zip", ".rar", ".7z")
    }
    deplaces = 0
    for nom in os.listdir(BUREAU):
        chemin = os.path.join(BUREAU, nom)
        if not os.path.isfile(chemin) or nom.lower().endswith(".lnk"):
            continue
        ext = os.path.splitext(nom)[1].lower()
        for dossier, exts in categories.items():
            if ext in exts:
                dest_dir = os.path.join(BUREAU, dossier)
                os.makedirs(dest_dir, exist_ok=True)
                shutil.move(chemin, os.path.join(dest_dir, nom))
                deplaces += 1
                break
    if deplaces:
        parler(f"C'est fait Virus, j'ai rangé {deplaces} fichiers de ton bureau dans leurs dossiers.")
    else:
        parler("Ton bureau est déjà bien rangé, Virus.")

def mode_developpeur(demande, parler):
    erreurs = []
    for f in os.listdir(SCRIPTS_DIR):
        if f.endswith(".py"):
            try:
                py_compile.compile(os.path.join(SCRIPTS_DIR, f), doraise=True)
            except Exception as e:
                erreurs.append(f"{f} : {e.msg}")
    if not erreurs:
        parler("Tous tes scripts Python sont propres et compilent sans aucune erreur, Virus.")
    else:
        parler("J'ai détecté une erreur dans " + " ; ".join(erreurs[:2]))

def mode_mission_projet(parler):
    parler("Je lance la mission de préparation de ton espace de travail, Virus.")
    os.makedirs(BACKUP_DIR, exist_ok=True)
    for f in os.listdir(SCRIPTS_DIR):
        src = os.path.join(SCRIPTS_DIR, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(BACKUP_DIR, f))
    try:
        lm_ok = requests.get("http://localhost:1234/v1/models", timeout=2).ok
    except Exception:
        lm_ok = False
    os.startfile(SCRIPTS_DIR)
    etat_lm = "LM Studio est prêt." if lm_ok else "Pense juste à démarrer le serveur dans LM Studio."
    parler(f"Mission terminée Virus : sauvegarde complète effectuée sur le disque D et dossier de travail ouvert. {etat_lm}")
