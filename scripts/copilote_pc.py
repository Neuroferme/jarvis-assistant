import os, io, base64, subprocess, requests, pyautogui
from PIL import ImageGrab

def diagnostic_pc():
    cmd = (
        "$cpu=(Get-CimInstance Win32_Processor).LoadPercentage;"
        "$os=Get-CimInstance Win32_OperatingSystem;"
        "$ram=100-[math]::Round(($os.FreePhysicalMemory/$os.TotalVisibleMemorySize)*100);"
        "$top=(Get-Process | Sort-Object CPU -Descending | Select-Object -First 3 -ExpandProperty ProcessName) -join ', ';"
        "Write-Output \"$cpu|$ram|$top\""
    )
    out = subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd], creationflags=0x08000000).decode("utf-8", errors="ignore").strip().split("|")
    try:
        g = subprocess.check_output(["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits"], creationflags=0x08000000).decode().strip().split(",")
        gpu_txt = f"GPU à {g[0].strip()} degrés et {g[1].strip()} pour cent de charge."
    except Exception:
        gpu_txt = ""
    try:
        lm = "LM Studio est bien en ligne." if requests.get("http://localhost:1234/v1/models", timeout=2).ok else "LM Studio ne répond pas."
    except Exception:
        lm = "LM Studio est fermé."
    return f"Virus, le processeur est à {out[0]} pour cent, la RAM à {out[1]} pour cent. Les applis les plus gourmandes sont : {out[2]}. {gpu_txt} {lm}"

def mode_copilote(demande, parler):
    parler("J'observe ton écran actif, Virus.")
    try:
        x, y = pyautogui.position()
        img = ImageGrab.grab(all_screens=True)
        # Recadrage autour de l'écran actif (1920x1080 autour du curseur, borné à l'image globale)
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
