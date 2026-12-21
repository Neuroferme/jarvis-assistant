import os, re, time, json, base64, requests, pyautogui, pyperclip
from io import BytesIO
from PIL import ImageGrab, ImageDraw

pyautogui.FAILSAFE = False
LM_URL = "http://localhost:1234/v1/chat/completions"
MODEL = "qwen3.5-4b"

def capture_grille():
    img = ImageGrab.grab(all_screens=True)
    ox, oy = img.getbbox()[0], img.getbbox()[1]
    w, h = img.size
    # Redimensionne a max 1600px de large pour une analyse rapide sur RTX 4060
    scale = min(1.0, 2560.0 / max(w, h))
    nw, nh = int(w * scale), int(h * scale)
    small = img.resize((nw, nh))
    draw = ImageDraw.Draw(small)
    # Trace une grille discrete tous les 100px avec coordonnees
    for x in range(0, nw, 100):
        draw.line([(x, 0), (x, nh)], fill=(255, 80, 80), width=1)
        draw.text((x + 2, 2), str(x), fill=(255, 220, 0))
    for y in range(0, nh, 100):
        draw.line([(0, y), (nw, y)], fill=(255, 80, 80), width=1)
        draw.text((2, y + 2), str(y), fill=(255, 220, 0))
    buf = BytesIO()
    small.save(buf, format="JPEG", quality=75)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return b64, ox, oy, scale



def cliquer_visuel(cible, parler_fn):
    import subprocess
    img = ImageGrab.grab(all_screens=True)
    ox, oy = img.getbbox()[0], img.getbbox()[1]
    mx, my = pyautogui.position()
    cx, cy = mx - ox, my - oy
    x1, y1 = max(0, cx - 300), max(0, cy - 300)
    x2, y2 = min(img.width, cx + 500), min(img.height, cy + 600)
    crop = img.crop((x1, y1, x2, y2))
    tmp_img = os.path.join(os.environ.get("TEMP", "."), "jarvis_zoom.png")
    crop.save(tmp_img)
    esc = cible.replace("'", "''")
    ps = f"""
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime]
    function Await($op, $type) {{
        $m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod }} | Select-Object -First 1
        $t = $m.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(); return $t.Result
    }}
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_img}')) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    $res = Await ($ocr.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    foreach ($line in $res.Lines) {{
        if ($line.Text -match [regex]::Escape('{esc}')) {{
            $w = $line.Words[0]
            Write-Output "$([int]($w.BoundingRect.X + $w.BoundingRect.Width / 2)),$([int]($w.BoundingRect.Y + $w.BoundingRect.Height / 2))"
            break
        }}
    }}
    """
    try:
        res_out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000, timeout=6).decode("utf-8", errors="ignore").strip()
        if "," in res_out:
            rx, ry = [int(v) for v in res_out.splitlines()[0].split(",")]
            pyautogui.moveTo(ox + x1 + rx, oy + y1 + ry, duration=0.12)
            pyautogui.click()
            parler_fn(f"J'ai cliqué sur {cible}.")
            return True
    except Exception:
        pass
    parler_fn(f"Je ne vois pas {cible} dans le menu.")
    return False

def decrire_ecran(question, parler_fn):
    try:
        _decrire_ecran_brut(question, parler_fn)
    except Exception:
        parler_fn("Je n'arrive pas à regarder l'écran avec ce modèle.")


def _decrire_ecran_brut(question, parler_fn):
        b64, _, _, _ = capture_grille()
        r = requests.post(LM_URL, json={
        "model": MODEL,
        "reasoning_effort": "none",
        "max_tokens": 140,
        "messages": [
            {"role": "system", "content": "Tu es Jarvis et tu vois en direct les ecrans Windows 11 de l'utilisateur. Decris clairement et naturellement en 2 phrases courtes ce qui est affiche a l'ecran ou reponds directement a sa question sans parler de grille ni de coordonnees. /no_think"},
            {"role": "user", "content": [
                {"type": "text", "text": question},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
            ]}
        ]
        }, timeout=30).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        parler_fn(r if r else "Je vois ton bureau Windows.")

def executer_mission(objectif, parler_fn, max_etapes=8):
    parler_fn("Je m'en occupe.")
    historique = []
    for etape in range(1, max_etapes + 1):
        b64, ox, oy, scale = capture_grille()
        sys_p = (
            "Tu es un agent autonome Windows 11 capable de voir les ecrans et controler souris/clavier. "
            "L'image a une grille avec les coordonnees X et Y affichees en jaune. "
            "Reponds UNIQUEMENT par un objet JSON valide parmi : "
            '{"action":"click","x":123,"y":456} | '
            '{"action":"double_click","x":123,"y":456} | '
            '{"action":"right_click","x":123,"y":456} | '
            '{"action":"type","text":"mon texte"} | '
            '{"action":"hotkey","keys":["win","d"]} | '
            '{"action":"scroll","amount":-600} | '
            '{"action":"done","say":"phrase courte de confirmation"}. '
            "Utilise 'done' des que l'objectif est atteint. /no_think"
        )
        msg_user = f"Objectif : {objectif}\nEtape {etape}/{max_etapes}. Actions deja faites : {historique[-4:]}"
        try:
            r = requests.post(LM_URL, json={
                "model": MODEL,
                "reasoning_effort": "none",
                "max_tokens": 120,
                "messages": [
                    {"role": "system", "content": sys_p},
                    {"role": "user", "content": [
                        {"type": "text", "text": msg_user},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
                    ]}
                ]
            }, timeout=30).json()["choices"][0]["message"]["content"]
            r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
            m = re.search(r"\{.*\}", r, flags=re.DOTALL)
            if not m:
                break
            act = json.loads(m.group(0))
            kind = act.get("action", "")
            historique.append(act)
            if kind == "done":
                parler_fn(act.get("say", "Mission terminée."))
                return
            elif kind in ("click", "double_click", "right_click"):
                rx = ox + int(act["x"] / scale)
                ry = oy + int(act["y"] / scale)
                pyautogui.moveTo(rx, ry, duration=0.15)
                if kind == "click": pyautogui.click()
                elif kind == "double_click": pyautogui.doubleClick()
                else: pyautogui.rightClick()
            elif kind == "type":
                pyperclip.copy(act.get("text", ""))
                pyautogui.hotkey("ctrl", "v")
            elif kind == "hotkey":
                pyautogui.hotkey(*act.get("keys", []))
            elif kind == "scroll":
                pyautogui.scroll(int(act.get("amount", -500)))
            time.sleep(0.6)
        except Exception as e:
            parler_fn("J'ai rencontré un blocage visuel.")
            return
    parler_fn("J'ai terminé les étapes prévues.")

cliquer_texte = cliquer_visuel
