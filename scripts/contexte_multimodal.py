import os, io, re, time, base64, subprocess, requests, pyautogui
from PIL import ImageGrab

try:
    from memoire_evolutive import rechercher_contexte_pertinent
except Exception:
    rechercher_contexte_pertinent = lambda q, limite=4: "L'utilisateur s'appelle Virus."

BUREAU = r"{{DESKTOP}}"
SCRIPTS_DIR = r"{{INSTALL}}\scripts"

def _collecter_fenetres_ouvertes():
    titres = [t.strip() for t in pyautogui.getAllTitles() if t.strip() and len(t.strip()) > 2]
    uniques = []
    for t in titres:
        if t not in uniques:
            uniques.append(t)
    return ", ".join(uniques[:10]) if uniques else "Aucune fenêtre détectée"

def _collecter_etat_pc():
    try:
        cmd = (
            "$cpu=(Get-CimInstance Win32_Processor).LoadPercentage;"
            "$os=Get-CimInstance Win32_OperatingSystem;"
            "$ram=100-[math]::Round(($os.FreePhysicalMemory/$os.TotalVisibleMemorySize)*100);"
            "Write-Output \"CPU $cpu%, RAM $ram%\""
        )
        return subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd], creationflags=0x08000000).decode("utf-8", errors="ignore").strip()
    except Exception:
        return "Etat PC normal"

def _collecter_fichiers_recents():
    recents = []
    maintenant = time.time()
    for dossier in (BUREAU, SCRIPTS_DIR):
        if not os.path.isdir(dossier):
            continue
        for f in os.listdir(dossier):
            fp = os.path.join(dossier, f)
            if os.path.isfile(fp) and (maintenant - os.path.getmtime(fp)) < 900:
                recents.append(f)
    return ", ".join(recents[:6]) if recents else "Aucun fichier modifié récemment"

def _capturer_ecran_actif_b64():
    x, y = pyautogui.position()
    img = ImageGrab.grab(all_screens=True)
    w, h = img.size
    left = max(0, min(x - 960, w - 1920))
    top = max(0, min(y - 540, h - 1080))
    zone = img.crop((left, top, min(w, left + 1920), min(h, top + 1080)))
    zone.thumbnail((1280, 720))
    buf = io.BytesIO()
    zone.save(buf, format="JPEG", quality=78)
    return base64.b64encode(buf.getvalue()).decode()

def analyser_situation_multimodale(demande, parler):
    try:
        b64_ecran = _capturer_ecran_actif_b64()
        fenetres = _collecter_fenetres_ouvertes()
        etat_pc = _collecter_etat_pc()
        fichiers = _collecter_fichiers_recents()
        souvenirs = rechercher_contexte_pertinent(f"{demande} {fenetres}", limite=4)

        prompt_contexte = (
            "Tu es Jarvis, l'assistant multimodal contextuel de Virus sur Windows 11.\n"
            "Analyse simultanément l'image de son écran actif et tout son contexte technique ci-dessous :\n"
            f"- Question de Virus : '{demande}'\n"
            f"- Fenêtres ouvertes : {fenetres}\n"
            f"- État du PC : {etat_pc}\n"
            f"- Fichiers récents (<15 min) : {fichiers}\n"
            f"- Souvenirs pertinents : {souvenirs}\n\n"
            "Identifie immédiatement l'application ou le problème visible à l'écran, explique la cause précise et donne la solution concrète à Virus en 2 ou 3 phrases courtes et directes. Sans emojis ni balises <think>. /no_think"
        )

        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 200,
            "temperature": 0.35,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_contexte},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_ecran}"}}
                ]
            }]
        }, timeout=35).json()["choices"][0]["message"]["content"]

        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        parler(r)
    except Exception:
        parler("Je n'ai pas pu croiser ton écran et le contexte, vérifie qu'un modèle avec vision est chargé dans LM Studio, Virus.")
