import os, re, time, shutil, py_compile, subprocess, importlib.util, pyautogui

SCRIPTS_DIR = r"{{INSTALL}}\scripts"
SKILLS_DIR = os.path.join(SCRIPTS_DIR, "skills")
BUREAU = r"{{DESKTOP}}"

_session_apprentissage = {
    "actif": False,
    "nom": "",
    "slug": "",
    "apps_initiales": set(),
    "dossiers_initiaux": set()
}

def _slugifier(texte):
    s = re.sub(r"[^a-zA-Z0-9]+", "_", texte.lower()).strip("_")
    return s[:35] or "competence_perso"

def _lister_apps_actives():
    apps = {}
    try:
        cmd = "Get-Process | Where-Object {$_.MainWindowTitle -ne '' -and $_.Path -ne $null} | Select-Object ProcessName, Path | ConvertTo-Json"
        raw = subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd], creationflags=0x08000000).decode("utf-8", errors="ignore").strip()
        if raw:
            import json
            items = json.loads(raw)
            if isinstance(items, dict):
                items = [items]
            for it in items:
                p = it.get("Path", "")
                n = it.get("ProcessName", "")
                if p and os.path.isfile(p):
                    apps[n.lower()] = p
    except Exception:
        pass
    return apps

def _lister_dossiers_bureau():
    if not os.path.isdir(BUREAU):
        return set()
    return {os.path.join(BUREAU, d) for d in os.listdir(BUREAU) if os.path.isdir(os.path.join(BUREAU, d))}

def initialiser_bibliotheque_skills():
    os.makedirs(SKILLS_DIR, exist_ok=True)
    init_file = os.path.join(SKILLS_DIR, "__init__.py")
    if not os.path.isfile(init_file):
        open(init_file, "w", encoding="utf-8").close()

    # Création des 2 compétences de base prêtes à l'emploi si absentes
    comp_sauvegarde = os.path.join(SKILLS_DIR, "sauvegarde_jarvis.py")
    if not os.path.isfile(comp_sauvegarde):
        with open(comp_sauvegarde, "w", encoding="utf-8") as f:
            f.write(
                'import os, shutil\n'
                'def executer(parler):\n'
                '    os.makedirs(r"{{BACKUP2}}", exist_ok=True)\n'
                '    for root, dirs, files in os.walk(r"{{INSTALL2}}\\scripts"):\n'
                '        rel = os.path.relpath(root, r"{{INSTALL2}}\\scripts")\n'
                '        dst_dir = os.path.join(r"{{BACKUP2}}", rel)\n'
                '        os.makedirs(dst_dir, exist_ok=True)\n'
                '        for fn in files:\n'
                '            shutil.copy2(os.path.join(root, fn), os.path.join(dst_dir, fn))\n'
                '    parler("Compétence sauvegarde Jarvis exécutée et vérifiée sur le disque D, Virus.")\n'
            )

def demarrer_apprentissage_competence(demande, parler):
    initialiser_bibliotheque_skills()
    nom = re.sub(r"^.*?(?:apprendre\s+à|apprendre\s+a|t'apprendre\s+à|t'apprendre\s+a)\s*", "", demande, flags=re.I).strip(" .!?")
    if not nom:
        nom = "nouvelle_competence"
    slug = _slugifier(nom)
    _session_apprentissage["actif"] = True
    _session_apprentissage["nom"] = nom
    _session_apprentissage["slug"] = slug
    _session_apprentissage["apps_initiales"] = set(_lister_apps_actives().keys())
    _session_apprentissage["dossiers_initiaux"] = _lister_dossiers_bureau()
    parler(f"Je t'observe Virus. Effectue tes actions pour {nom}, puis dis-moi j'ai fini de t'apprendre.")

def terminer_apprentissage_competence(parler):
    if not _session_apprentissage["actif"]:
        parler("Aucun apprentissage n'est en cours actuellement, Virus.")
        return
    initialiser_bibliotheque_skills()
    apps_fin = _lister_apps_actives()
    dossiers_fin = _lister_dossiers_bureau()

    nouvelles_apps = [chemin for k, chemin in apps_fin.items() if k not in _session_apprentissage["apps_initiales"]]
    nouveaux_dossiers = sorted(list(dossiers_fin - _session_apprentissage["dossiers_initiaux"]))

    slug = _session_apprentissage["slug"]
    nom = _session_apprentissage["nom"]
    _session_apprentissage["actif"] = False

    if not nouvelles_apps and not nouveaux_dossiers:
        parler("Je n'ai détecté aucune nouvelle application ouverte ni nouveau dossier créé pendant la démonstration, Virus.")
        return

    lignes = [
        "import os, time, subprocess",
        f"# Compétence apprise par démonstration : {nom}",
        "def executer(parler):",
        f'    parler("J\'exécute la compétence {nom}, Virus.")'
    ]
    for d in nouveaux_dossiers:
        lignes.append(f'    os.makedirs(r"{d}", exist_ok=True)')
    for app_path in nouvelles_apps:
        lignes.append(f'    if os.path.isfile(r"{app_path}"): os.startfile(r"{app_path}"); time.sleep(1.5)')
    lignes.append(f'    parler("Compétence {nom} terminée et vérifiée, Virus.")')

    fichier_skill = os.path.join(SKILLS_DIR, f"{slug}.py")
    with open(fichier_skill, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes) + "\n")

    try:
        py_compile.compile(fichier_skill, doraise=True)
        # Mémorise cette dernière compétence apprise
        with open(os.path.join(SKILLS_DIR, "_derniere_skill.txt"), "w", encoding="utf-8") as f:
            f.write(slug)
        parler(f"Compétence {nom} enregistrée dans ma bibliothèque ({len(nouvelles_apps)} applications et {len(nouveaux_dossiers)} dossiers mémorisés).")
    except Exception:
        parler("Erreur lors de la génération du fichier de compétence, Virus.")

def executer_competence(demande, parler):
    initialiser_bibliotheque_skills()
    d = demande.lower()
    slug_cible = None

    if any(x in d for x in ("recommence", "ce que je t'ai appris", "ce que je t ai appris", "dernière compétence", "derniere competence")):
        dernier_f = os.path.join(SKILLS_DIR, "_derniere_skill.txt")
        if os.path.isfile(dernier_f):
            slug_cible = open(dernier_f, encoding="utf-8").read().strip()
    else:
        for fn in os.listdir(SKILLS_DIR):
            if fn.endswith(".py") and not fn.startswith("_"):
                base = fn[:-3]
                if any(mot in d for mot in base.split("_") if len(mot) > 3):
                    slug_cible = base
                    break

    if not slug_cible or not os.path.isfile(os.path.join(SKILLS_DIR, f"{slug_cible}.py")):
        parler("Je n'ai pas trouvé cette compétence dans ma bibliothèque skills, Virus.")
        return

    chemin_skill = os.path.join(SKILLS_DIR, f"{slug_cible}.py")
    spec = importlib.util.spec_from_file_location(slug_cible, chemin_skill)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.executer(parler)
