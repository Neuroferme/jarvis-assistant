import os, re, json, datetime, subprocess, requests

# Imports des modules existants avec repli sécurisé
try:
    from super_jarvis import rechercher_fichier_pc, preparer_projet_video
except Exception:
    rechercher_fichier_pc, preparer_projet_video = None, None

try:
    from planificateur_json import _ouvrir_et_verifier_app, executer_plan_json
except Exception:
    _ouvrir_et_verifier_app, executer_plan_json = None, None

try:
    from modes_avances import mode_copilote
except Exception:
    mode_copilote = None

try:
    from copilote_pc import diagnostic_pc
except Exception:
    diagnostic_pc = None

try:
    from agent_bureau import decrire_ecran, cliquer_visuel, executer_mission
except Exception:
    decrire_ecran, cliquer_visuel, executer_mission = None, None, None

def outil_rechercher_fichier(param, parler):
    if rechercher_fichier_pc:
        rechercher_fichier_pc(f"trouve le fichier {param}", parler)
    else:
        parler("Module de recherche non chargé, Virus.")

def outil_ouvrir_application(param, parler):
    if _ouvrir_et_verifier_app:
        ok, msg = _ouvrir_et_verifier_app(param)
        parler(msg)
    else:
        os.startfile(param)
        parler(f"J'ai lancé {param}, Virus.")

def outil_analyser_ecran(param, parler):
    if mode_copilote:
        mode_copilote(param or "Analyse ce qui est affiché à l'écran", parler)
    elif decrire_ecran:
        decrire_ecran(param, parler)
    else:
        parler("Module vision non chargé, Virus.")

def outil_cliquer_visuel(param, parler):
    if cliquer_visuel:
        cliquer_visuel(param, parler)
    else:
        parler("Module de clic visuel non chargé, Virus.")

def outil_executer_mission(param, parler):
    if executer_plan_json:
        executer_plan_json(param, parler)
    elif executer_mission:
        executer_mission(param, parler)

def outil_creer_image(param, parler):
    dossier = r"{{DESKTOP}}\Creations_Images_Jarvis"
    os.makedirs(dossier, exist_ok=True)
    horo = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    fichier_prompt = os.path.join(dossier, f"Prompt_Image_{horo}.txt")
    with open(fichier_prompt, "w", encoding="utf-8") as f:
        f.write(f"SUJET : {param}\nPROMPT IA : Ultra-detailed cinematic shot of {param}, 8k resolution, dramatic lighting, photorealistic.\n")
    os.startfile(dossier)
    subprocess.Popen(["notepad.exe", fichier_prompt])
    parler(f"J'ai préparé ton dossier et ton prompt d'image pour {param} sur le bureau, Virus.")

def outil_creer_video(param, parler):
    if preparer_projet_video:
        preparer_projet_video(f"prépare une vidéo sur {param}", parler)
    else:
        parler("Module créatif vidéo non chargé, Virus.")

def outil_analyser_pc(param, parler):
    if diagnostic_pc:
        parler(diagnostic_pc())
    else:
        parler("Module diagnostic PC non chargé, Virus.")

OUTILS = {
    "rechercher_fichier": outil_rechercher_fichier,
    "ouvrir_application": outil_ouvrir_application,
    "analyser_ecran": outil_analyser_ecran,
    "cliquer_visuel": outil_cliquer_visuel,
    "executer_mission": outil_executer_mission,
    "creer_image": outil_creer_image,
    "creer_video": outil_creer_video,
    "analyser_pc": outil_analyser_pc
}

def choisir_et_executer_outil(demande, parler, fallback_chat):
    prompt = (
        "Tu es le sélecteur d'outils de Jarvis. Choisis l'unique outil adapté parmi cette liste stricte :\n"
        "- rechercher_fichier : trouver un fichier ou dossier sur le PC\n"
        "- ouvrir_application : lancer un logiciel (Chrome, LM Studio, VS Code, VLC, Calculatrice...)\n"
        "- analyser_ecran : regarder ou lire ce qui est affiché à l'écran\n"
        "- cliquer_visuel : cliquer sur un bouton ou texte visible à l'écran\n"
        "- executer_mission : accomplir une tâche multi-étapes sur Windows\n"
        "- creer_image : préparer ou générer une image\n"
        "- creer_video : préparer un projet vidéo complet\n"
        "- analyser_pc : vérifier CPU, RAM, température GPU ou lenteurs du PC\n"
        "- aucun : simple question, discussion, blague ou conseil\n\n"
        f"Demande de Virus : '{demande}'.\n"
        'Réponds UNIQUEMENT en JSON valide : {"outil": "nom_outil", "param": "parametre court"}. /no_think'
    )
    try:
        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 90,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=20).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        m = re.search(r"\{.*\}", r, flags=re.DOTALL)
        if m:
            choix = json.loads(m.group(0))
            nom_outil = str(choix.get("outil", "aucun")).strip().lower()
            param = str(choix.get("param", demande)).strip()
            if nom_outil in OUTILS:
                OUTILS[nom_outil](param, parler)
                return
    except Exception:
        pass
    fallback_chat(demande)
