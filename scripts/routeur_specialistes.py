import os, re, json, py_compile, subprocess, requests

SCRIPTS_DIR = r"{{INSTALL}}\scripts"
BUREAU = r"{{DESKTOP}}"

def _qwen(systeme, user_msg, max_tokens=450, temp=0.25):
    r = requests.post("http://localhost:1234/v1/chat/completions", json={
        "model": "qwen3.5-4b",
        "reasoning_effort": "none",
        "max_tokens": max_tokens,
        "temperature": temp,
        "messages": [
            {"role": "system", "content": systeme + " N'utilise JAMAIS d'emojis. Réponds sans balises <think>. /no_think"},
            {"role": "user", "content": user_msg}
        ]
    }, timeout=45).json()["choices"][0]["message"]["content"]
    return re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()

def agent_developpeur(demande):
    # 1. Inspecter les logs éventuels sur le Bureau ou dans scripts
    logs_trouves = []
    for dossier in (BUREAU, SCRIPTS_DIR):
        if not os.path.isdir(dossier):
            continue
        for f in os.listdir(dossier):
            if f.lower().endswith(".log") or "erreur" in f.lower():
                try:
                    contenu = open(os.path.join(dossier, f), encoding="utf-8", errors="ignore").read()[-1200:]
                    logs_trouves.append(f"--- LOG {f} ---\n{contenu}")
                except Exception:
                    pass

    # 2. Vérifier la syntaxe de tous les scripts Python et lire le script le plus pertinent
    erreurs_syntaxe = []
    extraits_scripts = []
    mots_demande = [m for m in re.findall(r"[a-zA-Zéèêàùç_]{4,}", demande.lower())]
    for f in os.listdir(SCRIPTS_DIR):
        if not f.endswith(".py"):
            continue
        fp = os.path.join(SCRIPTS_DIR, f)
        try:
            py_compile.compile(fp, doraise=True)
        except Exception as e:
            erreurs_syntaxe.append(f"{f} (ligne {getattr(e, 'lineno', '?')}): {getattr(e, 'msg', str(e))}")
        if any(m in f.lower() for m in mots_demande) or f in ("cerveau_agent.py", "super_jarvis.py", "createur_code.py"):
            try:
                code = open(fp, encoding="utf-8", errors="ignore").read()[:2200]
                extraits_scripts.append(f"--- SCRIPT {f} ---\n{code}")
            except Exception:
                pass

    contexte = (
        f"ERREURS SYNTAXE DETECTEES : {erreurs_syntaxe if erreurs_syntaxe else 'Aucune erreur de syntaxe Python.'}\n"
        + ("\n".join(logs_trouves[:2]) if logs_trouves else "Aucun fichier log d'erreur.") + "\n"
        + "\n".join(extraits_scripts[:2])
    )
    return _qwen(
        "Tu es l'Agent Développeur Python expert de Jarvis. Analyse les erreurs de syntaxe, les logs et le code fournis pour diagnostiquer précisément le problème et donner la solution claire à Virus en 2 ou 3 phrases courtes et directes.",
        f"Problème signalé par Virus : '{demande}'.\n\nDonnées techniques recueillies :\n{contexte}",
        max_tokens=220, temp=0.2
    )

def agent_pc(demande):
    cmd = (
        "$cpu=(Get-CimInstance Win32_Processor).LoadPercentage;"
        "$os=Get-CimInstance Win32_OperatingSystem;"
        "$ram=100-[math]::Round(($os.FreePhysicalMemory/$os.TotalVisibleMemorySize)*100);"
        "$top=(Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 4 -ExpandProperty ProcessName) -join ', ';"
        "Write-Output \"CPU:$cpu% RAM:$ram% TOP:$top\""
    )
    etat = subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd], creationflags=0x08000000).decode("utf-8", errors="ignore").strip()
    return _qwen(
        "Tu es l'Agent Système PC Windows 11 de Jarvis. Explique l'état du PC à Virus de manière directe et utile en 2 phrases courtes.",
        f"Question de Virus : '{demande}'. Métriques système actuelles : {etat}.",
        max_tokens=150, temp=0.3
    )

def coordinateur_principal(demande, parler, callbacks):
    # Jarvis Principal décide quel spécialiste mobiliser
    decision_raw = _qwen(
        "Tu es Jarvis Principal, le coordinateur multi-agents de Virus. Choisis l'unique spécialiste le plus adapté parmi :\n"
        "- DEVELOPPEUR : bug, erreur, script Python, programme qui ne marche plus, code, log\n"
        "- VISION : regarder l'écran, ce qui est affiché, fenêtre ouverte\n"
        "- CREATIF : idée vidéo, scénario, image, miniature, montage, création\n"
        "- PC : lenteur, processeur, mémoire, carte graphique, disque, processus Windows\n"
        "- GENERAL : discussion normale, culture générale, blague, conseil\n"
        'Réponds UNIQUEMENT par un JSON : {"agent": "NOM_AGENT"}',
        f"Demande de Virus : '{demande}'",
        max_tokens=60, temp=0.0
    )
    m = re.search(r'"agent"\s*:\s*"([A-Z]+)"', decision_raw)
    agent = m.group(1) if m else "GENERAL"

    if agent == "DEVELOPPEUR":
        parler(agent_developpeur(demande))
    elif agent == "VISION" and "vision" in callbacks:
        callbacks["vision"](demande, parler)
    elif agent == "CREATIF" and "creatif" in callbacks:
        callbacks["creatif"](demande, parler)
    elif agent == "PC":
        parler(agent_pc(demande))
    else:
        # Délègue au chat général fluide
        if "general" in callbacks:
            callbacks["general"](demande)
