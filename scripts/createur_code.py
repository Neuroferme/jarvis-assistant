import os, re, sys, shutil, tempfile, subprocess, requests

def dossier_bureau():
    for d in (os.path.join(os.path.expanduser("~"), "Desktop"), os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop")):
        if os.path.isdir(d):
            return d
    return os.path.expanduser("~")

def creer_fichier_bureau(demande, parler):
    veut_exe = any(x in demande.lower() for x in (".exe", "exÃƒÂ©cutable", "executable", "logiciel", "application"))
    parler("Je gÃƒÂ©nÃƒÂ¨re le code" + (" et je compile ton exÃƒÂ©cutable, patiente quelques secondes." if veut_exe else " sur ton bureau."))
    prompt = (
        "Tu es un generateur de code expert Python/Web. L'utilisateur demande : " + demande + "\n"
        "Si c'est un logiciel ou .exe, ecris un code Python 100% autonome avec interface graphique tkinter (sans dependances externes rares).\n"
        "Reponds UNIQUEMENT au format exact suivant, sans aucun texte avant ni apres :\n"
        "FICHIER: nom_du_fichier.py\n"
        "CODE:\n"
        "<tout le code complet, fonctionnel et pret a executer>"
    )
    try:
        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 2500,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=90).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()

        m_nom = re.search(r"FICHIER:\s*([^\r\n]+)", r)
        nom = re.sub(r'[\\/*?:"<>|]', "_", m_nom.group(1).strip()) if m_nom else "logiciel_jarvis.py"
        if veut_exe and not nom.endswith(".py"):
            nom = os.path.splitext(nom)[0] + ".py"

        code = r.split("CODE:", 1)[1].strip() if "CODE:" in r else r
        code = re.sub(r"^```[a-zA-Z0-9]*\r?\n", "", code)
        code = re.sub(r"\r?\n```$", "", code).strip()

        bureau = dossier_bureau()
        if veut_exe:
            tmp = tempfile.mkdtemp(prefix="jarvis_exe_")
            py_path = os.path.join(tmp, nom)
            with open(py_path, "w", encoding="utf-8") as f:
                f.write(code)
            exe_base = os.path.splitext(nom)[0]
            subprocess.run([
                sys.executable, "-m", "PyInstaller", "--onefile", "--noconsole",
                "--distpath", bureau, "--workpath", os.path.join(tmp, "build"),
                "--specpath", tmp, "--name", exe_base, py_path
            ], check=True, creationflags=0x08000000)
            shutil.rmtree(tmp, ignore_errors=True)
            parler(f"C'est prÃƒÂªt, ton exÃƒÂ©cutable {exe_base}.exe est sur ton bureau.")
        else:
            chemin = os.path.join(bureau, nom)
            with open(chemin, "w", encoding="utf-8") as f:
                f.write(code)
            parler(f"C'est fait, j'ai crÃƒÂ©ÃƒÂ© {nom} sur ton bureau.")
            os.startfile(chemin) if nom.endswith(".html") else subprocess.Popen(["notepad.exe", chemin])
    except Exception as e: open(os.path.join(dossier_bureau(), "erreur_exe.log"), "w", encoding="utf-8").write(str(e)); parler("Erreur, regarde erreur_exe.log sur ton bureau.")

