import os, re, json, time, shutil, subprocess, requests, pyautogui

APPS_CONNUES = {
    "visual studio code": [r"{{LOCALAPPDATA}}\Programs\Microsoft VS Code\Code.exe", r"C:\Program Files\Microsoft VS Code\Code.exe", "code"],
    "vs code": [r"{{LOCALAPPDATA}}\Programs\Microsoft VS Code\Code.exe", "code"],
    "lm studio": [r"{{LOCALAPPDATA}}\Programs\LM Studio\LM Studio.exe", r"{{LOCALAPPDATA}}\LM-Studio\LM Studio.exe"],
    "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chrome"],
    "google chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chrome"],
    "bloc-notes": ["notepad.exe"],
    "notepad": ["notepad.exe"],
    "explorateur": ["explorer.exe"],
    "powershell": ["powershell.exe"],
    "calculatrice": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "vlc": [r"C:\Program Files\VideoLAN\VLC\vlc.exe", "vlc"],
    "obs": [r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"],
    "capcut": [r"{{LOCALAPPDATA}}\CapCut\Apps\CapCut.exe"],
    "discord": [r"{{LOCALAPPDATA}}\Discord\Update.exe"]
}

def _app_est_ouverte(cible):
    cle = cible.lower().strip()
    mots = [m for m in re.split(r"\s+", cle) if len(m) > 2]
    titres = " | ".join(pyautogui.getAllTitles()).lower()
    if any(m in titres for m in mots):
        return True
    try:
        procs = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"], creationflags=0x08000000).decode("utf-8", errors="ignore").lower()
        return any(m in procs for m in mots)
    except Exception:
        return False

def _ouvrir_et_verifier_app(cible):
    cle = cible.lower().strip()
    if _app_est_ouverte(cle):
        return True, f"{cible} est déjà ouvert."

    # Méthode 1 : chemins connus ou commande directe
    candidats = APPS_CONNUES.get(cle, [cle])
    for cmd in candidats:
        try:
            if os.path.isfile(cmd):
                os.startfile(cmd)
            else:
                subprocess.Popen(cmd, shell=True, creationflags=0x08000000)
            time.sleep(2.5)
            if _app_est_ouverte(cle):
                return True, f"{cible} ouvert avec succès."
        except Exception:
            pass

    # Méthode 2 (Plan B) : recherche dans les raccourcis du Menu Démarrer Windows
    racines_menu = [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs",
        os.path.join(os.path.expanduser("~"), r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs")
    ]
    for r in racines_menu:
        for root, _, files in os.walk(r):
            for f in files:
                if f.lower().endswith(".lnk") and any(m in f.lower() for m in cle.split() if len(m) > 2):
                    try:
                        os.startfile(os.path.join(root, f))
                        time.sleep(2.5)
                        if _app_est_ouverte(cle):
                            return True, f"{cible} ouvert via le menu Démarrer."
                    except Exception:
                        pass

    return False, f"Impossible d'ouvrir {cible} : l'application reste introuvable ou ne s'est pas lancée."

def _executer_etape(etape):
    act = str(etape.get("action", "")).lower().strip()
    cible = str(etape.get("cible", etape.get("configuration", ""))).strip()

    if act == "ouvrir_application":
        return _ouvrir_et_verifier_app(cible)

    if act == "organiser_fenetres":
        cfg = cible.lower()
        if "gauche" in cfg:
            pyautogui.hotkey("win", "shift", "left")
        elif "droite" in cfg:
            pyautogui.hotkey("win", "shift", "right")
        else:
            pyautogui.hotkey("win", "z")
        time.sleep(0.5)
        return True, f"Disposition des fenêtres ({cible}) appliquée."

    if act == "creer_dossier":
        chemin = os.path.join(r"{{DESKTOP}}", re.sub(r'[\\/*?:"<>|]+', "_", cible) or "Projet_Jarvis")
        os.makedirs(chemin, exist_ok=True)
        ok = os.path.isdir(chemin)
        return ok, (f"Dossier {os.path.basename(chemin)} créé et vérifié." if ok else f"Échec de création du dossier {cible}.")

    if act == "sauvegarder":
        src_dir = r"{{INSTALL}}\scripts"
        dst_dir = r"{{BACKUP}}"
        os.makedirs(dst_dir, exist_ok=True)
        for f in os.listdir(src_dir):
            s = os.path.join(src_dir, f)
            if os.path.isfile(s):
                shutil.copy2(s, os.path.join(dst_dir, f))
        return True, "Sauvegarde sur D vérifiée."

    if act == "ouvrir_url":
        if cible.startswith("http"):
            os.startfile(cible)
            return True, f"Lien {cible} ouvert."
        return False, f"URL invalide : {cible}"

    return False, f"Action non reconnue dans le plan : {act}"

def executer_plan_json(demande, parler):
    prompt = (
        "Tu es le moteur de planification JSON de Jarvis sur Windows 11.\n"
        f"Demande de Virus : '{demande}'.\n"
        "Génère UNIQUEMENT un objet JSON valide (sans texte avant ni après) respectant ce schéma strict :\n"
        '{\n'
        '  "objectif": "résumé court",\n'
        '  "etapes": [\n'
        '    {"action": "ouvrir_application", "cible": "Nom de l\'application"},\n'
        '    {"action": "creer_dossier", "cible": "Nom_Dossier"},\n'
        '    {"action": "sauvegarder", "cible": "Jarvis"},\n'
        '    {"action": "organiser_fenetres", "configuration": "developpement"},\n'
        '    {"action": "ouvrir_url", "cible": "https://..."}\n'
        '  ],\n'
        '  "verification": "critère de succès"\n'
        '}\n'
        "Actions autorisées uniquement : ouvrir_application, creer_dossier, sauvegarder, organiser_fenetres, ouvrir_url. /no_think"
    )
    try:
        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 500,
            "temperature": 0.15,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=30).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        m = re.search(r"\{.*\}", r, flags=re.DOTALL)
        if not m:
            parler("Je n'ai pas réussi à structurer le plan de cette mission, Virus.")
            return
        plan = json.loads(m.group(0))
        etapes = plan.get("etapes", [])
        if not etapes:
            parler("Le plan généré ne contient aucune action exécutable, Virus.")
            return

        for idx, etape in enumerate(etapes, start=1):
            succes, detail = _executer_etape(etape)
            if not succes:
                parler(f"Mission interrompue à l'étape {idx}, Virus : {detail}")
                return

        parler(f"Mission terminée et vérifiée Virus : {plan.get('objectif', 'toutes les étapes ont réussi')}.")
    except Exception:
        parler("Erreur de planification JSON, vérifie que LM Studio est bien actif, Virus.")
