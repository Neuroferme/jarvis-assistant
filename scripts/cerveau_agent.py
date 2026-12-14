import os, re, json, datetime, urllib.parse, urllib.request, subprocess, requests

BUREAU = r"{{DESKTOP}}"

def _llm(prompt, max_tokens=1800, temp=0.5):
    r = requests.post("http://localhost:1234/v1/chat/completions", json={
        "model": "qwen3.5-4b",
        "reasoning_effort": "none",
        "max_tokens": max_tokens,
        "temperature": temp,
        "messages": [{"role": "user", "content": prompt + "\nRéponds directement sans balises <think>. /no_think"}]
    }, timeout=90).json()["choices"][0]["message"]["content"]
    return re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()

def recherche_web_rapide(requete):
    try:
        q = urllib.parse.quote(requete)
        url = f"https://duckduckgo.com{q}&format=json&no_html=1&skip_disambig=1"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
        notes = []
        if data.get("AbstractText"):
            notes.append(data["AbstractText"])
        for t in data.get("RelatedTopics", [])[:5]:
            if isinstance(t, dict) and t.get("Text"):
                notes.append("- " + t["Text"])
        return "\n".join(notes) if notes else "Aucun résumé web direct, utilisation des connaissances internes."
    except Exception:
        return "Recherche web indisponible, utilisation des connaissances internes."

def executer_objectif_autonome(objectif, parler):
    parler("Objectif reçu Virus. Je passe en mode agent autonome : je planifie, je recherche et je construis le projet.")
    try:
        # 1. COMPRENDRE & PLANIFIER
        plan_json = _llm(
            f"Analyse cet objectif de l'utilisateur : '{objectif}'.\n"
            "Renvoie UNIQUEMENT un JSON valide avec ces 3 clés exactes :\n"
            '{"titre": "Nom_Court_Sans_Espace", "requete_web": "mots cles recherche internet", "etapes": ["etape 1", "etape 2", "etape 3"]}',
            max_tokens=300, temp=0.2
        )
        m = re.search(r"\{.*\}", plan_json, flags=re.DOTALL)
        meta = json.loads(m.group(0)) if m else {"titre": "Mission_Jarvis", "requete_web": objectif, "etapes": ["Recherche", "Script", "Prompts"]}
        titre = re.sub(r'[\\/*?:"<>| ]+', "_", meta.get("titre", "Mission_Jarvis"))[:28]
        dossier = os.path.join(BUREAU, f"{titre}_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}")

        # 2. ORGANISER L'ESPACE DE TRAVAIL
        sous_dossiers = ("01_Plan_et_Recherche", "02_Script_Principal", "03_Prompts_Visuels_Videos", "04_Rendu_Final")
        for sd_nom in sous_dossiers:
            os.makedirs(os.path.join(dossier, sd_nom), exist_ok=True)

        # 3. RECHERCHER SUR INTERNET
        infos_web = recherche_web_rapide(meta.get("requete_web", objectif))
        f_rech = os.path.join(dossier, "01_Plan_et_Recherche", "01_Plan_et_Sources_Web.txt")
        with open(f_rech, "w", encoding="utf-8") as f:
            f.write(f"OBJECTIF : {objectif}\nPLAN D'ACTION : {', '.join(meta.get('etapes', []))}\n\nRECHERCHE WEB :\n{infos_web}\n")

        # 4. AGIR : GENERER LE SCRIPT & LES PROMPTS
        f_script = os.path.join(dossier, "02_Script_Principal", "02_Script_Complet.txt")
        f_prompts = os.path.join(dossier, "03_Prompts_Visuels_Videos", "03_Prompts_IA.txt")

        script_txt = _llm(
            f"En t'appuyant sur ces informations :\n{infos_web}\n\n"
            f"Rédige le contenu complet, structuré et prêt à l'emploi pour l'objectif : '{objectif}'.\n"
            "Inclus une accroche forte, les parties détaillées et une conclusion."
        )
        with open(f_script, "w", encoding="utf-8") as f:
            f.write(script_txt)

        prompts_txt = _llm(
            f"Pour l'objectif '{objectif}', génère 6 prompts visuels ultra-détaillés (style cinématographique, éclairage, cadrage) "
            "prêts à copier-coller dans un générateur d'images ou de vidéos IA, ainsi qu'une miniature accrocheuse."
        )
        with open(f_prompts, "w", encoding="utf-8") as f:
            f.write(prompts_txt)

        # 5. OBSERVER, VERIFIER & CORRIGER SI NECESSAIRE
        rapport_verif = []
        for cible, label in ((f_rech, "Plan et recherche"), (f_script, "Script principal"), (f_prompts, "Prompts visuels")):
            if not os.path.isfile(cible) or os.path.getsize(cible) < 120:
                # Auto-correction
                contenu_secours = _llm(f"Génère un contenu complet et détaillé pour '{label}' concernant l'objectif : {objectif}")
                with open(cible, "w", encoding="utf-8") as f:
                    f.write(contenu_secours)
                rapport_verif.append(f"[CORRIGÉ] {label}")
            else:
                rapport_verif.append(f"[OK - {os.path.getsize(cible)} octets] {label}")

        with open(os.path.join(dossier, "04_Rendu_Final", "Rapport_Agent_Jarvis.txt"), "w", encoding="utf-8") as f:
            f.write("VÉRIFICATION AUTONOME JARVIS :\n" + "\n".join(rapport_verif))

        # 6. PRESENTER LE RESULTAT
        os.startfile(dossier)
        subprocess.Popen(["notepad.exe", f_script])
        parler(f"Mission accomplie Virus ! J'ai recherché les infos, rédigé le script, préparé les prompts visuels, vérifié tous les fichiers et ouvert le dossier {titre} sur ton bureau.")
    except Exception as e:
        parler("J'ai rencontré un blocage pendant l'exécution de l'objectif, vérifie que LM Studio est bien démarré.")
