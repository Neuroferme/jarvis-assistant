import os, re, sys, shutil, tempfile, subprocess, requests

def dossier_bureau():
    for d in (os.path.join(os.path.expanduser("~"), "Desktop"), os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop")):
        if os.path.isdir(d):
            return d
    return os.path.expanduser("~")

def dossier_creations():
    """Dossier 'Jarvis creation' du bureau (celui qui existe deja, sinon on le cree), cree sinon."""
    b = dossier_bureau()
    try:
        for n in os.listdir(b):
            if os.path.isdir(os.path.join(b, n)) and n.lower().startswith("jarvis cr"):
                return os.path.join(b, n)
    except Exception:
        pass
    d = os.path.join(b, "Jarvis cr\u00e9ation")
    try:
        os.makedirs(d, exist_ok=True)
        return d
    except Exception:
        return b

_EXEMPLE_METEO = r'''import tkinter as tk
import json, urllib.request, urllib.parse, threading

CODES = {0: "Ciel dégagé", 1: "Plutôt dégagé", 2: "Partiellement nuageux", 3: "Couvert", 45: "Brouillard", 48: "Brouillard givrant", 51: "Bruine légère", 53: "Bruine", 55: "Bruine forte", 61: "Pluie faible", 63: "Pluie", 65: "Pluie forte", 71: "Neige faible", 73: "Neige", 75: "Neige forte", 80: "Averses", 81: "Averses", 82: "Fortes averses", 95: "Orage", 96: "Orage avec grêle", 99: "Orage violent"}

def get_json(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))

def chercher_ville(nom):
    d = get_json("https://geocoding-api.open-meteo.com/v1/search?count=1&language=fr&name=" + urllib.parse.quote(nom))
    r = d["results"][0]
    return r["name"], r["latitude"], r["longitude"]

def meteo(lat, lon):
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&timezone=auto&forecast_days=3"
           "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
           "&daily=temperature_2m_max,temperature_2m_min,weather_code") % (lat, lon)
    return get_json(url)

class App:
    def __init__(self, racine):
        self.racine = racine
        racine.title("Météo")
        racine.geometry("430x430")
        self.ville = tk.StringVar(value="__VILLE__")
        haut = tk.Frame(racine)
        haut.pack(pady=8)
        e = tk.Entry(haut, textvariable=self.ville, width=22, font=("Segoe UI", 12))
        e.pack(side="left")
        e.bind("<Return>", lambda ev: self.rafraichir())
        tk.Button(haut, text="Afficher", command=self.rafraichir).pack(side="left", padx=6)
        self.titre = tk.Label(racine, font=("Segoe UI", 16, "bold"))
        self.titre.pack()
        self.temp = tk.Label(racine, font=("Segoe UI", 40))
        self.temp.pack()
        self.detail = tk.Label(racine, font=("Segoe UI", 12), justify="left")
        self.detail.pack(pady=6)
        self.rafraichir()

    def rafraichir(self):
        self.titre.config(text="Chargement...")
        threading.Thread(target=self.charger, daemon=True).start()

    def charger(self):
        try:
            nom, lat, lon = chercher_ville(self.ville.get().strip() or "__VILLE__")
            d = meteo(lat, lon)
            c, j = d["current"], d["daily"]
            lignes = [CODES.get(c["weather_code"], ""), "Humidité : %s %%" % c["relative_humidity_2m"], "Vent : %s km/h" % c["wind_speed_10m"], ""]
            for i in range(len(j["time"])):
                lignes.append("%s : %s° / %s°  %s" % (j["time"][i], round(j["temperature_2m_min"][i]), round(j["temperature_2m_max"][i]), CODES.get(j["weather_code"][i], "")))
            res = (nom, "%s °C" % round(c["temperature_2m"]), "\n".join(lignes))
        except Exception as e:
            res = ("Erreur", "-- °C", "Impossible de récupérer la météo (internet ? ville ?)\n%s" % e)
        self.racine.after(0, lambda: self.afficher(res))

    def afficher(self, res):
        self.titre.config(text=res[0])
        self.temp.config(text=res[1])
        self.detail.config(text=res[2])

racine = tk.Tk()
App(racine)
racine.mainloop()
'''

_CONSIGNES = (
    "\nREGLES OBLIGATOIRES pour le programme :\n"
    "- Il doit afficher de VRAIES donnees des le lancement : pas de valeurs bidon, pas de '--', pas de liste fixe de villes. "
    "Pour une ville, mets un champ de saisie (Entry) avec un bouton.\n"
    "- Pour des donnees en ligne, utilise uniquement la bibliotheque standard (urllib.request et json), avec des API gratuites SANS cle. "
    "Les appels reseau se font dans un thread (threading) et on affiche un message clair si internet ne marche pas.\n"
    "- Chaque methode appelee dans une classe s'ecrit self.nom(...). Verifie que chaque nom utilise existe.\n"
    "- Interface lisible, grandes polices, titre de fenetre en francais.\n"
)


def _ville_par_defaut():
    try:
        import json as _j
        f = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reglages_assistant.json")
        v = _j.load(open(f, encoding="utf-8")).get("ville")
        return (v or "Paris").split(",")[0].strip() or "Paris"
    except Exception:
        return "Paris"


def _modeles_a_essayer():
    """Modeles LM Studio a essayer, dans l'ordre : ceux de code d'abord, puis le modele de discussion regle sur CE PC."""
    dispo = []
    try:
        dispo = [m.get("id", "") for m in requests.get("http://localhost:1234/v1/models", timeout=5).json().get("data", [])]
    except Exception:
        pass
    dispo = [m for m in dispo if m and "embed" not in m.lower()]
    liste = [m for m in dispo if "coder" in m.lower()]
    reglage = ""
    try:
        import json as _j
        f = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reglages_assistant.json")
        reglage = _j.load(open(f, encoding="utf-8")).get("modele_discussion") or ""
    except Exception:
        pass
    if not liste:
        liste = ["qwen2.5-coder-7b-instruct"] if not dispo else []     # LM Studio ne repond pas a la liste : on tente quand meme
    liste.append(reglage or "qwen3.5-4b")
    if dispo and liste[-1] not in dispo:                               # le modele regle n'est pas la : on prend un modele de discussion present
        autres = [m for m in dispo if "coder" not in m.lower() and "-vl" not in m.lower() and "deepseek" not in m.lower()]
        if autres:
            liste.append(autres[0])
    vus, res = set(), []
    for m in liste:
        if m and m not in vus:
            vus.add(m)
            res.append(m)
    return res[:4]


def _assurer_pyinstaller(parler):
    """PyInstaller fabrique le .exe. S'il manque sur ce PC, on l'installe une fois."""
    try:
        r = subprocess.run([sys.executable, "-m", "PyInstaller", "--version"], capture_output=True, timeout=60, creationflags=0x08000000)
        if r.returncode == 0:
            return
    except Exception:
        pass
    parler("J'installe l'outil qui fabrique les exécutables, ça prend une minute.")
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "pyinstaller"], check=True, timeout=600, creationflags=0x08000000)


def _tester_python(code):
    """Lance le programme quelques secondes : s'il plante tout de suite on renvoie l'erreur, s'il tourne encore c'est bon."""
    try:
        compile(code, "programme", "exec")
    except SyntaxError as e:
        return "Erreur de syntaxe ligne %s : %s" % (e.lineno, e.msg)
    tmp = tempfile.mkdtemp(prefix="jarvis_test_")
    try:
        fp = os.path.join(tmp, "test_programme.py")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(code)
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            py = py[:-len("pythonw.exe")] + "python.exe"
        try:
            p = subprocess.run([py, fp], capture_output=True, text=True, timeout=6, creationflags=0x08000000)
        except subprocess.TimeoutExpired:
            return ""                      # il tourne toujours : bon signe
        return (p.stderr or "")[-1500:] if p.returncode != 0 else ""
    except Exception:
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def creer_fichier_bureau(demande, parler):
    veut_exe = any(x in demande.lower() for x in (".exe", "exécutable", "executable", "logiciel", "application"))
    parler("Je génère le code" + (" et je compile ton exécutable, patiente quelques secondes." if veut_exe else " sur ton bureau."))
    prompt = (
        "Tu es un generateur de code expert Python/Web. L'utilisateur demande : " + demande + "\n"
        "Si c'est un logiciel ou .exe, ecris un code Python 100% autonome avec interface graphique tkinter (sans dependances externes rares).\n"
        "Reponds UNIQUEMENT au format exact suivant, sans aucun texte avant ni apres :\n"
        "FICHIER: nom_du_fichier.py\n"
        "CODE:\n"
        "<tout le code complet, fonctionnel et pret a executer>"
    )
    prompt += _CONSIGNES
    if re.search(r"m[ée]t[ée]o", demande, re.I):
        prompt += ("\nVoici un exemple COMPLET et TESTE d'application meteo. Reprends-le tel quel en l'adaptant a la demande "
                   "(garde les memes API Open-Meteo) :\n" + _EXEMPLE_METEO.replace("__VILLE__", _ville_par_defaut()))
    try:
        messages = [{"role": "user", "content": prompt}]
        nom, code, derniere_erreur = "logiciel_jarvis.py", "", ""
        for essai in range(3):
            r = None
            for modele in _modeles_a_essayer():      # le modele de code d'abord, puis celui de discussion regle sur ce PC
                try:
                    rep = requests.post("http://localhost:1234/v1/chat/completions", json={
                        "model": modele,
                        "max_tokens": 3500,
                        "temperature": 0.2,
                        "messages": messages
                    }, timeout=300).json()
                    r = rep["choices"][0]["message"]["content"]
                    if r and r.strip():
                        break
                except Exception:
                    r = None
            if not r:
                raise RuntimeError("LM Studio ne repond pas (modele de code introuvable ou non charge)")
            r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()

            m_nom = re.search(r"FICHIER:\s*([^\r\n]+)", r)
            nom = re.sub(r'[\\/*?:"<>|]', "_", m_nom.group(1).strip()) if m_nom else "logiciel_jarvis.py"
            if veut_exe and not nom.endswith(".py"):
                nom = os.path.splitext(nom)[0] + ".py"

            code = r.split("CODE:", 1)[1].strip() if "CODE:" in r else r
            code = re.sub(r"^```[a-zA-Z0-9]*\r?\n", "", code)
            code = re.sub(r"\r?\n```$", "", code).strip()

            if not nom.endswith(".py"):
                break                      # page web ou autre : pas de test possible
            derniere_erreur = _tester_python(code)
            if not derniere_erreur:
                break
            if essai == 0:
                parler("Il y a une petite erreur dans mon code, je la corrige.")
            messages = messages + [
                {"role": "assistant", "content": r},
                {"role": "user", "content": "Ce programme plante avec cette erreur :\n" + derniere_erreur[-900:] +
                 "\nCorrige-le et renvoie le fichier COMPLET au meme format (FICHIER: puis CODE:), sans aucun texte autour."},
            ]
        if derniere_erreur:
            open(os.path.join(dossier_creations(), "erreur_exe.log"), "w", encoding="utf-8").write(
                "Le code genere plante encore apres 3 essais :\n" + derniere_erreur + "\n\n--- CODE ---\n" + code)
            parler("Je n'ai pas réussi à écrire un programme qui marche. Regarde erreur_exe.log dans le dossier Jarvis création.")
            return

        bureau = dossier_creations()
        try:
            with open(os.path.join(bureau, nom), "w", encoding="utf-8") as f:
                f.write(code)            # on garde le programme (code source) a cote de l'exe
        except Exception:
            pass
        if veut_exe:
            tmp = tempfile.mkdtemp(prefix="jarvis_exe_")
            py_path = os.path.join(tmp, nom)
            with open(py_path, "w", encoding="utf-8") as f:
                f.write(code)
            exe_base = os.path.splitext(nom)[0]
            _assurer_pyinstaller(parler)
            subprocess.run([
                sys.executable, "-m", "PyInstaller", "--onefile", "--noconsole",
                "--distpath", bureau, "--workpath", os.path.join(tmp, "build"),
                "--specpath", tmp, "--name", exe_base, py_path
            ], check=True, creationflags=0x08000000)
            shutil.rmtree(tmp, ignore_errors=True)
            parler(f"C'est prêt, ton exécutable {exe_base}.exe est dans le dossier Jarvis création, sur ton bureau.")
        else:
            chemin = os.path.join(bureau, nom)
            with open(chemin, "w", encoding="utf-8") as f:
                f.write(code)
            parler(f"C'est fait, j'ai créé {nom} dans le dossier Jarvis création, sur ton bureau.")
            os.startfile(chemin) if nom.endswith(".html") else subprocess.Popen(["notepad.exe", chemin])
    except Exception as e: open(os.path.join(dossier_creations(), "erreur_exe.log"), "w", encoding="utf-8").write(str(e)); parler("Erreur, regarde erreur_exe.log dans le dossier Jarvis création.")

