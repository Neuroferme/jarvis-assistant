import os, re, json, time, shutil, sqlite3, difflib, datetime, py_compile, subprocess, requests

SCRIPTS_DIR = r"{{INSTALL}}\scripts"
BACKUP_DIR = r"{{BACKUP}}"
BUREAU = r"{{DESKTOP}}"
DB_INDEX = os.path.join(SCRIPTS_DIR, "index_fichiers_pc.db")
JOURNAL_TECH = os.path.join(SCRIPTS_DIR, "JOURNAL_TECHNIQUE.md")
ETAT_MISSION_F = os.path.join(SCRIPTS_DIR, "etat_mission.json")

_modification_en_attente = {
    "fichier_cible": "",
    "nouveau_code": "",
    "resume": "",
    "expire_a": 0.0
}

def modification_code_en_attente():
    return time.time() < _modification_en_attente["expire_a"] and bool(_modification_en_attente["fichier_cible"])

def noter_journal_technique(entree):
    horo = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(JOURNAL_TECH, "a", encoding="utf-8") as f:
        f.write(f"- **[{horo}]** {entree}\n")

# 1. VRAM RTX 4060 (8 Go) + Diagnostic complet
def verifier_vram_rtx4060(parler):
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free,memory.total,temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits"],
            creationflags=0x08000000
        ).decode().strip().split(",")
        used, free, total, temp, util = [x.strip() for x in out]
        avis = "Tu as largement assez de VRAM pour un modèle 8B ou 9B." if int(free) > 2500 else "Attention, la VRAM libre est basse, évite de charger un second modèle lourd."
        parler(f"Virus, ta RTX 4060 utilise {used} méga sur {total}, il reste {free} méga de VRAM libre, température {temp} degrés. {avis}")
    except Exception:
        parler("Je n'ai pas pu lire la VRAM de la carte graphique, Virus.")

# 2. Index SQLite plein texte (recherche par CONTENU dans tes fichiers)
def indexer_fichiers_pc():
    conn = sqlite3.connect(DB_INDEX)
    cur = conn.cursor()
    cur.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(chemin, nom, contenu)")
    cur.execute("DELETE FROM docs")
    racines = [SCRIPTS_DIR, BUREAU, os.path.join(os.path.expanduser("~"), "Documents")]
    exts = (".py", ".txt", ".md", ".json", ".html", ".ps1", ".bat", ".log")
    total = 0
    for r in racines:
        if not os.path.isdir(r):
            continue
        for root, dirs, files in os.walk(r):
            dirs[:] = [d for d in dirs if not d.startswith((".", "\\$", "__pycache__"))]
            for fn in files:
                if fn.lower().endswith(exts):
                    fp = os.path.join(root, fn)
                    try:
                        if os.path.getsize(fp) <= 300_000:
                            txt = open(fp, encoding="utf-8", errors="ignore").read()
                            cur.execute("INSERT INTO docs (chemin, nom, contenu) VALUES (?, ?, ?)", (fp, fn, txt))
                            total += 1
                    except Exception:
                        pass
    conn.commit()
    conn.close()
    return total

def rechercher_par_contenu_sqlite(demande, parler):
    mots = re.findall(r"[a-zA-Z0-9_éèêàùç]{3,}", demande.lower())
    stop = {"quels", "fichiers", "fichier", "python", "utilisent", "utilise", "retrouve", "cherche", "contenant", "dans", "mon", "mes", "pour", "avec", "qui", "que", "est", "les", "des"}
    cles = [m for m in mots if m not in stop]
    if not cles:
        parler("Quel mot-clé ou fonction dois-je chercher à l'intérieur de tes fichiers, Virus ?")
        return

    if not os.path.isfile(DB_INDEX) or (time.time() - os.path.getmtime(DB_INDEX)) > 600:
        indexer_fichiers_pc()

    conn = sqlite3.connect(DB_INDEX)
    cur = conn.cursor()
    requete_fts = " AND ".join(f'"{c}"' for c in cles[:4])
    try:
        rows = cur.execute("SELECT chemin, nom FROM docs WHERE docs MATCH ? LIMIT 6", (requete_fts,)).fetchall()
    except Exception:
        rows = []
    conn.close()

    if not rows:
        parler(f"Je n'ai trouvé aucun fichier contenant {' et '.join(cles)}, Virus.")
        return

    noms = ", ".join(r[1] for r in rows[:4])
    parler(f"J'ai trouvé {len(rows)} fichiers correspondants : {noms}. J'ouvre le premier.")
    subprocess.Popen(["explorer", "/select,", rows[0][0]])

# 3. Assistant Développeur avec aperçu diff + bac à sable + accord avant modification
def proposer_evolution_script(demande, parler):
    cible = None
    for fn in os.listdir(SCRIPTS_DIR):
        if fn.endswith(".py") and fn[:-3].lower() in demande.lower():
            cible = os.path.join(SCRIPTS_DIR, fn)
            break
    if not cible:
        parler("Précise le nom du script Python de Jarvis que tu veux améliorer, Virus.")
        return

    code_actuel = open(cible, encoding="utf-8").read()
    prompt = (
        "Tu es l'Assistant Développeur senior de Jarvis. Voici le code actuel du fichier "
        f"'{os.path.basename(cible)}' :\n```python\n{code_actuel}\n```\n\n"
        f"Modification demandée par Virus : '{demande}'.\n"
        "Renvoie UNIQUEMENT le code Python complet mis à jour (sans texte avant ni après, sans balises markdown ```, sans <think>). /no_think"
    )
    try:
        r = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": "qwen3.5-4b",
            "reasoning_effort": "none",
            "max_tokens": 3500,
            "temperature": 0.15,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=90).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        r = re.sub(r"^```(?:python)?\s*|\s*```$", "", r, flags=re.DOTALL).strip()

        # Test de compilation en bac à sable avant toute proposition
        tmp_test = os.path.join(os.environ.get("TEMP", "."), "jarvis_dev_preview.py")
        with open(tmp_test, "w", encoding="utf-8") as f:
            f.write(r)
        py_compile.compile(tmp_test, doraise=True)

        # Génère l'aperçu des différences (diff) et l'ouvre dans le Bloc-notes
        diff_txt = "\n".join(difflib.unified_diff(
            code_actuel.splitlines(), r.splitlines(),
            fromfile="AVANT_" + os.path.basename(cible),
            tofile="APRES_" + os.path.basename(cible),
            lineterm=""
        )) or "Aucune différence détectée."
        apercu = os.path.join(BUREAU, "Apercu_Modification_Jarvis.txt")
        with open(apercu, "w", encoding="utf-8") as f:
            f.write(f"APERÇU DES MODIFICATIONS ({os.path.basename(cible)})\n{'='*50}\n{diff_txt}\n")
        subprocess.Popen(["notepad.exe", apercu])

        _modification_en_attente["fichier_cible"] = cible
        _modification_en_attente["nouveau_code"] = r
        _modification_en_attente["resume"] = f"Modification de {os.path.basename(cible)} ({demande})"
        _modification_en_attente["expire_a"] = time.time() + 60
        parler(f"J'ai testé la modification de {os.path.basename(cible)} sans erreur et ouvert l'aperçu sur ton bureau. Dis oui si tu veux que je l'applique, Virus.")
    except Exception as e:
        parler(f"Je n'ai pas validé la modification car le test de syntaxe a échoué, Virus.")

def appliquer_modification_approuvee(parler):
    cible = _modification_en_attente["fichier_cible"]
    code = _modification_en_attente["nouveau_code"]
    resume = _modification_en_attente["resume"]
    _modification_en_attente["expire_a"] = 0.0
    if not cible or not code:
        parler("Il n'y a plus de modification en attente, Virus.")
        return

    os.makedirs(BACKUP_DIR, exist_ok=True)
    shutil.copy2(cible, os.path.join(BACKUP_DIR, os.path.basename(cible) + ".bak"))
    with open(cible, "w", encoding="utf-8") as f:
        f.write(code)
    py_compile.compile(cible, doraise=True)
    noter_journal_technique(resume)
    parler(f"C'est fait et vérifié Virus : sauvegarde créée sur D, {os.path.basename(cible)} mis à jour et consigné dans ton journal technique.")

# 4. Sauvegarde et reprise d'une mission interrompue
def sauver_etat_mission(objectif, etapes_restantes):
    with open(ETAT_MISSION_F, "w", encoding="utf-8") as f:
        json.dump({"objectif": objectif, "etapes_restantes": etapes_restantes, "date": time.time()}, f, ensure_ascii=False, indent=2)

def reprendre_mission_interrompue(parler):
    if not os.path.isfile(ETAT_MISSION_F):
        parler("Aucune mission interrompue à reprendre, Virus.")
        return
    data = json.load(open(ETAT_MISSION_F, encoding="utf-8"))
    etapes = data.get("etapes_restantes", [])
    if not etapes:
        parler("La dernière mission enregistrée était déjà terminée, Virus.")
        return
    from jarvis_core import core
    parler(f"Je reprends la mission interrompue : {data.get('objectif', '')}, Virus.")
    for etape in etapes:
        core._executer_action_brute(etape.get("outil", ""), etape.get("param", ""), parler)
    os.remove(ETAT_MISSION_F)
    parler("Mission interrompue reprise et terminée, Virus.")
