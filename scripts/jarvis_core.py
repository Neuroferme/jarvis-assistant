import os, re, json, time, subprocess, requests

# Connexion aux 6 piliers existants de Jarvis
from memoire_evolutive import rechercher_contexte_pertinent, enregistrer_episode, apprendre_fait
from catalogue_outils import OUTILS
from verificateur_actions import verifier_dossier, verifier_fichier, verifier_application_ouverte
from gestionnaire_skills import executer_competence

BUREAU = r"{{DESKTOP}}"

class JarvisIntelligenceCore:
    def __init__(self):
        self.brain_url = "http://localhost:1234/v1/chat/completions"
        self.model = "qwen3.5-4b"

    def _brain_llm(self, prompt, max_tokens=450, temp=0.15):
        r = requests.post(self.brain_url, json={
            "model": self.model,
            "reasoning_effort": "none",
            "max_tokens": max_tokens,
            "temperature": temp,
            "messages": [{"role": "user", "content": prompt + "\nRéponds uniquement en JSON valide sans balises <think>. /no_think"}]
        }, timeout=35).json()["choices"][0]["message"]["content"]
        r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
        m = re.search(r"\{.*\}", r, flags=re.DOTALL)
        return json.loads(m.group(0)) if m else {}

    def planifier(self, demande, souvenirs):
        """1. BRAIN + MEMORY : Analyse l'intention et produit un plan structuré."""
        prompt = (
            "Tu es JARVIS BRAIN (Intelligence Core) de Virus sur Windows 11.\n"
            f"Souvenirs pertinents : {souvenirs}\n"
            f"Demande de Virus : '{demande}'.\n"
            "Choisis si la demande est une simple conversation ('chat') ou une mission nécessitant des outils ('mission').\n"
            "Outils disponibles : rechercher_fichier, ouvrir_application, analyser_ecran, cliquer_visuel, executer_mission, creer_image, creer_video, analyser_pc, creer_dossier, creer_fichier.\n"
            "Schéma JSON attendu :\n"
            '{"type": "mission" ou "chat", "objectif": "résumé", "etapes": [{"outil": "nom_outil", "param": "valeur", "verification": "dossier|fichier|application|aucune"}]}'
        )
        return self._brain_llm(prompt, max_tokens=400, temp=0.1)

    def _verifier_etape(self, etape, parler_muet):
        """4. VERIFIER : Contrôle matériel réel de la réussite."""
        verif = str(etape.get("verification", "aucune")).lower()
        param = str(etape.get("param", "")).strip()
        if verif == "dossier":
            chemin = os.path.join(BUREAU, re.sub(r'[\\/*?:"<>|]+', "_", param))
            return os.path.isdir(chemin), f"Dossier introuvable : {chemin}"
        if verif == "fichier":
            nom = param if "." in param else param + ".txt"
            chemin = os.path.join(BUREAU, nom)
            return os.path.isfile(chemin), f"Fichier introuvable : {chemin}"
        if verif == "application":
            ok = verifier_application_ouverte(param, lambda _: None, attente=1.5)
            return ok, f"Application {param} non détectée dans les processus/fenêtres"
        return True, "OK"

    def _executer_action_brute(self, outil, param, parler):
        if outil == "creer_dossier":
            chemin = os.path.join(BUREAU, re.sub(r'[\\/*?:"<>|]+', "_", param) or "Nouveau_Dossier")
            os.makedirs(chemin, exist_ok=True)
            return
        if outil == "creer_fichier":
            nom = param if "." in param else (param or "nouveau_fichier") + ".txt"
            open(os.path.join(BUREAU, nom), "w", encoding="utf-8").close()
            return
        if outil in OUTILS:
            OUTILS[outil](param, parler)

    def _nouvelle_strategie(self, etape, erreur_detectee):
        """5. AUTO-CORRECTION : Analyse l'échec et génère une stratégie alternative."""
        prompt = (
            "Tu es le module d'auto-correction de JARVIS BRAIN.\n"
            f"L'étape suivante a échoué : {json.dumps(etape, ensure_ascii=False)}\n"
            f"Erreur détectée : {erreur_detectee}\n"
            "Propose une nouvelle stratégie alternative (outil ou paramètre différent) pour contourner l'échec sur Windows 11.\n"
            'Renvoie UNIQUEMENT un JSON : {"outil": "nom_outil", "param": "nouveau_parametre", "verification": "dossier|fichier|application|aucune"}'
        )
        return self._brain_llm(prompt, max_tokens=200, temp=0.2)

    def traiter_avec_core(self, demande, parler, fallback_chat):
        try:
            # Étape 1 : Recherche ciblée en mémoire
            souvenirs = rechercher_contexte_pertinent(demande, limite=4)

            # Étape 2 : Planification par Jarvis Brain
            plan = self.planifier(demande, souvenirs)
            if not plan or plan.get("type") != "mission" or not plan.get("etapes"):
                fallback_chat(demande)
                return

            # Étape 3 : Exécution + Vérification + Boucle d'auto-correction
            for idx, etape in enumerate(plan["etapes"], start=1):
                outil = str(etape.get("outil", "")).strip().lower()
                param = str(etape.get("param", "")).strip()

                self._executer_action_brute(outil, param, parler)
                succes, raison_echec = self._verifier_etape(etape, parler)

                # Si échec détecté -> Analyse -> Nouvelle stratégie -> Nouvelle tentative -> Vérification
                if not succes:
                    parler(f"Échec détecté à l'étape {idx} Virus, j'analyse l'erreur et je tente une nouvelle stratégie.")
                    plan_b = self._nouvelle_strategie(etape, raison_echec)
                    if plan_b and plan_b.get("outil"):
                        self._executer_action_brute(plan_b["outil"], plan_b.get("param", param), parler)
                        succes_b, raison_b = self._verifier_etape(plan_b, parler)
                        if not succes_b:
                            parler(f"La seconde tentative a aussi échoué Virus : {raison_b}.")
                            return
                        apprendre_fait(f"Contournement validé pour {outil} ({param}) -> {plan_b.get('outil')} ({plan_b.get('param')})", categorie="technique")
                    else:
                        parler(f"Impossible de contourner l'erreur à l'étape {idx} : {raison_echec}.")
                        return

            enregistrer_episode(f"Jarvis Core : {plan.get('objectif', demande)}")
            parler(f"Mission accomplie et vérifiée par mon noyau central, Virus : {plan.get('objectif', 'tout est prêt')}.")
        except Exception:
            fallback_chat(demande)

core = JarvisIntelligenceCore()
