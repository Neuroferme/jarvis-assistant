import os, glob, time, subprocess

DOSSIERS_JEUX = [
    r"{{DESKTOP}}\Jeux",
    r"D:\Jeux",
    r"D:\Games",
    r"C:\Program Files (x86)\Steam\steamapps\common",
    r"D:\SteamLibrary\steamapps\common"
]

def lancer_jeu(nom_jeu: str) -> str:
    nom = nom_jeu.lower().strip()
    if "fortnite" in nom or "fort night" in nom:
        for p in [
            r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe",
            r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe"
        ]:
            if os.path.exists(p):
                subprocess.Popen([p])
                time.sleep(4)
                break
        os.startfile("com.epicgames.launcher://apps/fn%3A4fe75bbc5a674f4f9b356b5c90567da5%3AFortnite?action=launch")
        return "Je lance Fortnite."
    if "neuroferme" in nom or "neuro ferme" in nom:
        c = r"{{LOCALAPPDATA}}\Neuroferme\Neuroferme_Lanceur.exe"
        if os.path.exists(c):
            subprocess.Popen([c, "--jouer"], cwd=os.path.dirname(c))
            return "Je lance Neuroferme."
        return "Lanceur Neuroferme introuvable."
    if "call" in nom or "cod" in nom:
        r = glob.glob(r"{{DESKTOP}}\Jeux\*Call*")
        if r:
            os.startfile(r[0])
            return "Je lance Call of Duty."
    for dos in DOSSIERS_JEUX:
        if not os.path.exists(dos):
            continue
        for r, _, fs in os.walk(dos):
            for f in fs:
                fl = f.lower()
                if nom in fl and fl.endswith((".lnk", ".url", ".exe")) and not any(m in fl for m in ["unins", "crash", "redist", "setup"]):
                    os.startfile(os.path.join(r, f))
                    return f"Je lance {nom_jeu}."
    return f"Je n'ai pas trouvé {nom_jeu}."
