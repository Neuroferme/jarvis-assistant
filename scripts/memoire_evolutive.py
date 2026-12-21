import os, re, json, datetime

MEM_PATH = r"{{INSTALL}}\scripts\memoire_jarvis.json"

MEMOIRE_DEFAUT = {
    "personnelle": [
        "L'utilisateur s'appelle Virus, tutoie-le et appelle-le Virus.",
        "Configuration multi-écrans : 5 moniteurs sous Windows 11.",
        "Voix préférée : masculine posée (HenriNeural)."
    ],
    "technique": [
        "Dossier principal des scripts Jarvis : {{INSTALL2}}\\scripts",
        "Dossier de sauvegarde sécurisée : {{BACKUP2}}",
        "Serveur LLM local : LM Studio sur http://localhost:1234 avec le modèle qwen3.5-4b",
        "Bureau Windows réel : {{DESKTOP2}}",
        "Réglage micro optimal à 30 cm : niveau Windows à 71% et seuil vocal à 0.048."
    ],
    "procedurale": {},
    "episodique": []
}

def _nom_utilisateur():
    """Le prénom de la personne, d'après reglages_assistant.json (à côté du journal). Sans fichier : Virus."""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(MEM_PATH)), "reglages_assistant.json"), encoding="utf-8") as f:
            n = str(json.load(f).get("nom_utilisateur", "")).strip()
        if n:
            return n
    except Exception:
        pass
    return "Virus"


def _assainir(data):
    """Sur le PC de quelqu'un d'autre que Virus : on retire ses souvenirs de départ qui ne sont pas les siens (5 écrans, voix...) et on met son prénom."""
    nom = _nom_utilisateur()
    if nom == "Virus":
        return data
    try:
        data["personnelle"] = [f.replace("Virus", nom) for f in data.get("personnelle", [])
                               if not re.search(r"5 moniteurs|multi-[ée]crans|HenriNeural", str(f), re.I)]
        data["technique"] = [str(f).replace("Virus", nom) for f in data.get("technique", [])
                             if not re.search(r"71%|seuil vocal|30 cm", str(f), re.I)]
    except Exception:
        pass
    return data


def charger_mem():
    return _assainir(_charger_mem_brut())


def _charger_mem_brut():
    if not os.path.isfile(MEM_PATH):
        sauver_mem(MEMOIRE_DEFAUT)
        return json.loads(json.dumps(MEMOIRE_DEFAUT))
    try:
        data = json.load(open(MEM_PATH, encoding="utf-8"))
        # Migration douce si ancien format
        if "faits" in data or "routines" in data:
            nouvelle = json.loads(json.dumps(MEMOIRE_DEFAUT))
            for f in data.get("faits", []):
                if f not in nouvelle["personnelle"]:
                    nouvelle["personnelle"].append(f)
            nouvelle["procedurale"].update(data.get("routines", {}))
            sauver_mem(nouvelle)
            return nouvelle
        for k, v in MEMOIRE_DEFAUT.items():
            if k not in data:
                data[k] = v
        return data
    except Exception:
        return json.loads(json.dumps(MEMOIRE_DEFAUT))

def sauver_mem(data):
    os.makedirs(os.path.dirname(MEM_PATH), exist_ok=True)
    with open(MEM_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def apprendre_fait(texte, categorie="personnelle"):
    texte = texte.strip()
    if not texte:
        return
    data = charger_mem()
    # Détection automatique si c'est un fait technique
    mots_tech = ("chemin", "dossier", "script", "python", "erreur", "bug", "lm studio", "modèle", "modele", "gpu", "rtx", "micro", "exe")
    if categorie == "personnelle" and any(m in texte.lower() for m in mots_tech):
        categorie = "technique"
    if texte not in data[categorie]:
        data[categorie].append(texte)
        sauver_mem(data)

def enregistrer_episode(resume_mission):
    data = charger_mem()
    horodatage = datetime.datetime.now().strftime("%d/%m/%Y à %H:%M")
    entree = f"[{horodatage}] {resume_mission.strip()}"
    data["episodique"].append(entree)
    # Garde les 40 épisodes les plus récents
    data["episodique"] = data["episodique"][-40:]
    sauver_mem(data)

def apprendre_routine(declencheur, action):
    cle = declencheur.strip().lower()
    if not cle or not action.strip():
        return
    data = charger_mem()
    data["procedurale"][cle] = action.strip()
    sauver_mem(data)

def chercher_routine(demande):
    d = demande.lower()
    data = charger_mem()
    for cle, action in data.get("procedurale", {}).items():
        if cle in d:
            return action
    return None

def rechercher_contexte_pertinent(requete="", limite=5):
    """Ne renvoie QUE les souvenirs pertinents pour la requête actuelle (évite de saturer le LLM)."""
    data = charger_mem()
    if not requete:
        _n = _nom_utilisateur()
        return "L'utilisateur s'appelle Virus (5 écrans, Windows 11)." if _n == "Virus" else "L'utilisateur s'appelle " + _n + "."

    mots = set(re.findall(r"[a-zA-Zéèêàùç0-9_]{3,}", requete.lower()))
    candidats = []

    # Toujours inclure l'identité de base
    candidats.append((10, "L'utilisateur s'appelle " + _nom_utilisateur() + "."))

    for f in data.get("personnelle", []):
        score = sum(2 for m in mots if m in f.lower())
        if score > 0:
            candidats.append((score, f"[Préférence] {f}"))

    for f in data.get("technique", []):
        score = sum(3 for m in mots if m in f.lower())
        if score > 0:
            candidats.append((score, f"[Technique] {f}"))

    for ep in reversed(data.get("episodique", [])):
        score = sum(3 for m in mots if m in ep.lower())
        if score > 0:
            candidats.append((score, f"[Historique] {ep}"))

    candidats.sort(key=lambda x: x[0], reverse=True)
    selection = []
    for _, txt in candidats:
        if txt not in selection:
            selection.append(txt)
        if len(selection) >= limite:
            break
    return " ".join(selection)

def resume_faits(requete=""):
    return rechercher_contexte_pertinent(requete, limite=5)
