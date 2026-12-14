# Test seul : n'est PAS relie a Jarvis. Ne modifie rien d'autre que debug_mistral.txt/.png
import time, sys
from playwright.sync_api import sync_playwright
BASE = r"{{INSTALL}}"
PROFIL = BASE + r"\profil_mistral"
QUESTION = "Reponds uniquement par le mot BONJOUR_JARVIS, rien d'autre."
SEL = ('textarea, div[contenteditable="true"], div[role="textbox"]')

def trace(page, raison):
    try:
        txt = page.inner_text("body")
        with open(BASE + r"\debug_mistral.txt", "w", encoding="utf-8") as f:
            f.write("RAISON : %s\nADRESSE : %s\nTITRE : %s\n\n--- DEBUT ---\n%s\n\n--- FIN ---\n%s\n" % (raison, page.url, page.title(), txt[:1500], txt[-2500:]))
        page.screenshot(path=BASE + r"\debug_mistral.png")
    except Exception as e:
        print("trace impossible :", e)

with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(PROFIL, channel="chrome", headless=False,
        args=["--disable-blink-features=AutomationControlled", "--disable-backgrounding-occluded-windows",
              "--disable-renderer-backgrounding", "--disable-features=CalculateNativeWinOcclusion",
              "--window-size=760,560", "--window-position=40,40"],
        ignore_default_args=["--enable-automation"], no_viewport=True)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://chat.mistral.ai/chat", wait_until="domcontentloaded", timeout=45000)
        champ = page.locator(SEL).first
        try:
            champ.wait_for(state="visible", timeout=30000)
        except Exception:
            trace(page, "champ de saisie introuvable (connecte ou bloque ?)")
            print("RESULTAT : champ introuvable, voir debug_mistral.txt"); sys.exit(0)
        champ.click(); champ.fill(QUESTION); time.sleep(0.8)
        page.keyboard.press("Enter"); time.sleep(3)
        t0 = time.time(); ok = False
        while time.time() - t0 < 60:
            time.sleep(3)
            txt = page.inner_text("body")
            # la question contient aussi le mot : on cherche une 2e apparition
            if txt.count("BONJOUR_JARVIS") >= 2:
                ok = True; break
        trace(page, "reponse recue" if ok else "pas de reponse")
        print("RESULTAT :", "Mistral a repondu" if ok else "pas de reponse a temps", "- voir debug_mistral.txt")
    finally:
        ctx.close()
