import os, re, time, datetime, subprocess, requests, pyautogui

def bureau_win():
    return r"{{DESKTOP}}"

def rechercher_fichier_pc(demande, parler):
    mot = re.sub(r"^.*?(?:trouve|cherche|retrouve|localise)\s+(?:le\s+fichier|la\s+vidéo|la\s+video|l'image|le\s+dossier|le|la|les|un|une|mon|ma|mes)?\s*", "", demande, flags=re.I)
    mot = re.sub(r"\s+(?:sur\s+le\s+disque|sur\s+mon\s+pc|dans\s+mes\s+fichiers).*$", "", mot, flags=re.I).strip(" .!?")
    if not mot:
        parler("Quel nom de fichier dois-je chercher, Virus ?")
        return
    parler(f"Je cherche {mot} sur ton PC, Virus.")
    racines = [
        bureau_win(),
        os.path.join(os.path.expanduser("~"), "Documents"),
        os.path.join(os.path.expanduser("~"), "Downloads"),
        os.path.join(os.path.expanduser("~"), "Videos"),
        os.path.join(os.path.expanduser("~"), "Pictures"),
        "D:\\"
    ]
    trouves = []
    for r in racines:
        if not os.path.exists(r):
            continue
        for root, dirs, files in os.walk(r):
            dirs[:] = [d for d in dirs if not d.startswith((".", "$", "Windows", "Program"))]
            for f in files:
                if mot.lower() in f.lower():
                    trouves.append(os.path.join(root, f))
                    if len(trouves) >= 5:
                        break
            if len(trouves) >= 5:
                break
        if len(trouves) >= 5:
            break

    if not trouves:
        parler(f"Je n'ai trouvé aucun fichier contenant {mot}, Virus.")
        return
    premier = trouves[0]
    parler(f"J'ai trouvé {os.path.basename(premier)}, je te l'ouvre.")
    subprocess.Popen(["explorer", "/select,", premier])

def gerer_5_ecrans(demande, parler):
    d = demande.lower()
    if "gauche" in d:
        pyautogui.hotkey("win", "shift", "left")
        parler("Fenêtre envoyée sur l'écran de gauche.")
    elif "droite" in d:
        pyautogui.hotkey("win", "shift", "right")
        parler("Fenêtre envoyée sur l'écran de droite.")
    elif "plein écran" in d or "plein ecran" in d or "agrandis" in d:
        pyautogui.hotkey("win", "up")
        parler("Fenêtre mise en plein écran.")
    elif "minimise" in d or "réduis" in d or "reduis" in d:
        pyautogui.hotkey("win", "down")
        parler("Fenêtre réduite.")
    elif "range" in d or "organise" in d or "mosaique" in d or "mosaïque" in d:
        pyautogui.hotkey("win", "z")
        parler("Menu d'organisation des écrans ouvert, Virus.")
    else:
        parler("Dis-moi si je dois envoyer la fenêtre à gauche, à droite ou en plein écran.")

def preparer_projet_video(demande, parler):
    sujet = re.sub(r"^.*?(?:prépare|prepare|crée|cree|fais)\s+(?:une\s+vidéo|une\s+video|un\s+projet\s+vidéo|un\s+projet\s+video|un\s+scénario|un\s+scenario)\s*(?:sur|à\s+propos\s+de|de|d')?\s*", "", demande, flags=re.I).strip(" .!?")
    if not sujet:
        sujet = "Nouveau_Projet"
    parler(f"Je prépare ton dossier de réalisation vidéo sur {sujet}, Virus.")
    horodatage = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    nom_dossier = "Projet_Video_" + re.sub(r'[\\/*?:"<>| ]+', "_", sujet)[:30] + "_" + horodatage
    dossier_projet = os.path.join(bureau_win(), nom_dossier)
    for sous in ("01_Scenario", "02_Images_IA", "03_Videos_IA", "04_Audio_Voix", "05_Montage_Final"):
        os.makedirs(os.path.join(dossier_projet, sous), exist_ok=True)

    prompt = (
        f"Tu es un realisateur et scenariste video expert. Prepare un kit de production complet pour une video sur : '{sujet}'.\n"
        "Structure ta reponse clairement avec :\n"
        "1. TITRE ACCROCHEUR & CONCEPT\n"
        "2. SCENARIO & VOIX-OFF (intro, developpement, conclusion)\n"
        "3. DECOUPAGE DES SCENES & PROMPTS GENERATEUR D'IMAGES / VIDEOS (5 a 6 prompts detailles prets a copier-coller)\n"
        "4. TIMELINE DE MONTAGE CONSEILLEE (timing, musique, transitions)\n"
        "Sans balises think. /no_think"
    )
    try:
        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 2200,
            "temperature": 0.65,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=90).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        fichier_plan = os.path.join(dossier_projet, "01_Scenario", "Plan_Production_Complet.txt")
        with open(fichier_plan, "w", encoding="utf-8") as f:
            f.write(r)
        os.startfile(dossier_projet)
        subprocess.Popen(["notepad.exe", fichier_plan])
        parler(f"C'est prêt Virus ! Ton dossier {nom_dossier} et ton scénario complet sont ouverts sur ton bureau.")
    except Exception:
        os.startfile(dossier_projet)
        parler("J'ai créé l'arborescence des dossiers sur ton bureau, mais LM Studio n'a pas répondu pour le scénario.")
