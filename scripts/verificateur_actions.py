import os, time, py_compile, subprocess, pyautogui
from PIL import ImageGrab, ImageChops

def verifier_dossier(chemin, nom, parler):
    if os.path.isdir(chemin):
        parler(f"C'est fait et vérifié Virus, le dossier {nom} est bien présent sur ton bureau.")
        return True
    parler(f"Échec Virus : j'ai tenté de créer le dossier {nom}, mais il n'existe pas sur le disque.")
    return False

def verifier_fichier(chemin, nom, parler, taille_min=0):
    if not os.path.isfile(chemin):
        parler(f"Échec Virus : le fichier {nom} est introuvable après création.")
        return False
    taille = os.path.getsize(chemin)
    if taille < taille_min:
        parler(f"Attention Virus : le fichier {nom} existe mais semble incomplet ({taille} octets).")
        return False
    parler(f"C'est fait et vérifié Virus, le fichier {nom} est bien créé.")
    return True

def verifier_script_python(chemin, parler):
    try:
        py_compile.compile(chemin, doraise=True)
        parler(f"Script {os.path.basename(chemin)} vérifié et compilé sans erreur, Virus.")
        return True
    except Exception as e:
        parler(f"Erreur détectée dans {os.path.basename(chemin)} à la ligne {getattr(e, 'lineno', '?')} : {getattr(e, 'msg', str(e))}.")
        return False

def verifier_application_ouverte(nom_app, parler, attente=2.0):
    time.sleep(attente)
    mots = [m.lower() for m in nom_app.split() if len(m) > 2]
    titres = " | ".join(pyautogui.getAllTitles()).lower()
    procs = ""
    try:
        procs = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"], creationflags=0x08000000).decode("utf-8", errors="ignore").lower()
    except Exception:
        pass
    if any(m in titres or m in procs for m in mots):
        parler(f"C'est vérifié Virus, {nom_app} est bien ouvert.")
        return True
    parler(f"Attention Virus, {nom_app} ne s'est pas ouvert.")
    return False

def cliquer_et_verifier_ecran(x=None, y=None, parler=None):
    avant = ImageGrab.grab(all_screens=True).resize((640, 360))
    if x is not None and y is not None:
        pyautogui.click(x, y)
    else:
        pyautogui.click()
    time.sleep(0.6)
    apres = ImageGrab.grab(all_screens=True).resize((640, 360))
    diff = ImageChops.difference(avant, apres).getbbox()
    if diff is not None:
        if parler:
            parler("Cliqué et vérifié Virus, l'interface a bien réagi.")
        return True
    if parler:
        parler("J'ai cliqué, mais l'écran n'a pas changé, Virus.")
    return False
