import os, re, sys, time, wave, math, struct, base64, asyncio, requests, edge_tts, pygame, pyautogui, speech_recognition as sr

sys.path.insert(0, r"{{INSTALL}}\scripts")
from agent_bureau import executer_mission, decrire_ecran, cliquer_visuel
from memoire_evolutive import apprendre_fait, apprendre_routine, chercher_routine, resume_faits, sauver_mem

pyautogui.FAILSAFE = False
pygame.mixer.init()

def bip(f=850, ms=150):
    p = os.path.join(os.environ.get("TEMP", "."), f"b_{f}.wav")
    if not os.path.exists(p):
        with wave.open(p, "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"".join(struct.pack("<h", int(16000 * math.sin(2 * math.pi * f * i / 22050))) for i in range(int(22050 * ms / 1000))))
    pygame.mixer.Sound(p).play()

async def _tts(t, p):
    await edge_tts.Communicate(t, "fr-FR-DeniseNeural", rate="+8%").save(p)

def parler(t):
    if not t:
        return
    p = os.path.join(os.environ.get("TEMP", "."), f"j_{int(time.time()*1000)}.mp3")
    try:
        asyncio.run(_tts(t, p))
        pygame.mixer.music.load(p)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
        pygame.mixer.music.unload()
    finally:
        if os.path.exists(p):
            os.remove(p)

r = sr.Recognizer()
r.energy_threshold = 150
r.dynamic_energy_threshold = True
r.non_speaking_duration = 0.2; r.pause_threshold = 0.30

bip(850, 180)

with sr.Microphone(device_index=1) as src:
    r.adjust_for_ambient_noise(src, duration=0.6)
    while True:
        try:
            txt = r.recognize_google(r.listen(src, phrase_time_limit=7), language="fr-FR").lower().strip()
            if not any(m in txt for m in ("jarvis", "jarvice", "gervis", "jar vis")):
                continue
            bip(850, 70)
            dem = re.sub(r"^.*?(?:jarvis|jarvice|gervis|jar vis)\b", "", txt).strip(" ,.!?")
            if "heure" in dem: import datetime; n=datetime.datetime.now(); parler(f"Il est {n.hour} heures {n.minute:02d}."); continue
            if not dem:
                parler("Oui, je t'ÃƒÆ’Ã‚Â©coute.")
                continue
            if any(x in dem for x in ["musique", "playlist", "chanson"]):
                os.startfile(base64.b64decode("aHR0cHM6Ly93d3cueW91dHViZS5jb20vd2F0Y2g/dj1kNkJ6Q0VrR2QzSSZsaXN0PVJEZDZCekNFa0dkM0k=").decode())
                parler("Je lance ta playlist.")
                continue
            if "clic droit" in dem and "bureau" in dem:
                pyautogui.hotkey("win", "d")
                time.sleep(0.3)
                pyautogui.rightClick()
                parler("Clic droit sur le bureau.")
                continue
            if any(k in dem for k in ["clique", "cliquer", "clic"]) and "droit" not in dem:
                c = re.sub(r"^.*?(?:clique sur|cliquer sur|clique|cliquer|clic sur|clic)\s*", "", dem).strip(" .!?")
                if c:
                    cliquer_visuel(c, parler)
                else:
                    pyautogui.click()
                    parler("CliquÃƒÆ’Ã‚Â©.")
                continue
            if any(k in dem for k in ["regarde", "vois", "ÃƒÆ’Ã‚Â©cran", "ecran", "fenÃƒÆ’Ã‚Âªtre", "fenetre"]):
                decrire_ecran(dem, parler)
                continue
            if any(dem.startswith(p) for p in ("retiens que ", "retiens ", "apprends que ")):
                fait = re.sub(r"^(?:retiens que|retiens|apprends que)\s+", "", dem).strip(" .!?")
                apprendre_fait(fait)
                parler("C'est retenu.")
                continue
            if any(k in dem for k in ["fais ", "crÃƒÆ’Ã‚Â©e", "cree", "ferme ", "ouvre "]):
                executer_mission(dem, parler)
                continue
            rep = requests.post("http://localhost:1234/v1/chat/completions", json={
                "model": "qwen3.5-4b",
                "reasoning_effort": "none",
                "max_tokens": 80,
                "messages": [
                    {"role": "system", "content": f"Tu es Jarvis sur Windows 11. {resume_faits()}. Reponds en 1 phrase courte. /no_think"},
                    {"role": "user", "content": dem}
                ]
            }, timeout=20).json()["choices"][0]["message"]["content"]
            parler(re.sub(r"<think>.*?</think>", "", rep, flags=re.DOTALL).strip())
        except Exception:
            pass
