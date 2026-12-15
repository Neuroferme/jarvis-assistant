import os, io, re, sys, json, time, base64, tempfile, subprocess, urllib.parse, urllib.request, requests, pyautogui
from PIL import ImageGrab

try:
    from memoire_evolutive import apprendre_fait, enregistrer_episode
except Exception:
    apprendre_fait = lambda *a, **k: None
    enregistrer_episode = lambda *a, **k: None

MODELE = os.environ.get("JARVIS_LM_MODEL", "qwen3.5-4b")   # modele leger actuel (donne par Jarvis)
BUREAU = r"{{DESKTOP}}"
SCRIPTS_DIR = r"{{INSTALL}}\scripts"

def _env_local():
    return f"OS: Windows 11 64-bit | Python: {sys.version.split()[0]} | GPU: NVIDIA RTX 4060 | LLM: LM Studio (" + MODELE + ")"

def _capturer_ecran_b64():
    x, y = pyautogui.position()
    img = ImageGrab.grab(all_screens=True)
    w, h = img.size
    left = max(0, min(x - 960, w - 1920))
    top = max(0, min(y - 540, h - 1080))
    zone = img.crop((left, top, min(w, left + 1920), min(h, top + 1080)))
    zone.thumbnail((1280, 720))
    buf = io.BytesIO()
    zone.save(buf, format="JPEG", quality=78)
    return base64.b64encode(buf.getvalue()).decode()

def _lire_logs_recents():
    logs = []
    for d in (BUREAU, SCRIPTS_DIR):
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.lower().endswith(".log") or "erreur" in f.lower():
                fp = os.path.join(d, f)
                if os.path.isfile(fp):
                    try:
                        logs.append(f"[{f}] : " + open(fp, encoding="utf-8", errors="ignore").read()[-900:])
                    except Exception:
                        pass
    return "\n".join(logs[:2]) if logs else "Aucun fichier log récent."

def _rechercher_doc_web(requete):
    resultats = []
    try:
        q = urllib.parse.quote(f"{requete} python windows documentation solution")
        url = f"https://api.duckduckgo.com/?q={q}&format=json&no_html=1&skip_disambig=1"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
        if data.get("AbstractText"):
            resultats.append("Doc principale : " + data["AbstractText"])
        for rel in data.get("RelatedTopics", [])[:5]:
            if isinstance(rel, dict) and rel.get("Text"):
                resultats.append("- " + rel["Text"])
    except Exception:
        pass
    return "\n".join(resultats) if resultats else "Documentation web directe limitée, analyse basée sur les spécifications officielles Python 3.13 / Windows 11."

def _tester_en_sandbox(code_test):
    """Exécute un petit test de validation dans un dossier temporaire isolé (jamais dans les vrais scripts)."""
    if not code_test or len(code_test.strip()) < 10:
        return False, "Aucun code de test exécutable fourni."
    # Bloque toute instruction destructive dans le test sandbox
    interdits = ("shutil.rmtree", "os.remove", "os.unlink", "format ", "del ", "rd ", "rmdir")
    if any(m in code_test.lower() for m in interdits):
        return False, "Test bloqué par sécurité (instruction de suppression détectée)."
    with tempfile.TemporaryDirectory(prefix="jarvis_sandbox_") as tmpdir:
        test_file = os.path.join(tmpdir, "test_correctif.py")
        code_test = code_test.replace('\\n', '\n').replace('\\t', '\t')
        with open(test_file, "w", encoding="utf-8") as f:
            f.write(code_test)
        try:
            proc = subprocess.run(
                [sys.executable, test_file],
                cwd=tmpdir,
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=0x08000000
            )
            if proc.returncode == 0:
                return True, f"Test réussi en bac à sable (sortie : {proc.stdout.strip()[:120] or 'OK'})."
            return False, f"Échec du test en bac à sable : {proc.stderr.strip()[:180]}"
        except Exception as e:
            return False, f"Timeout ou exception en bac à sable : {str(e)}"

def rechercher_et_corriger_erreur(demande, parler):
    try:
        b64_ecran = _capturer_ecran_b64()
        logs = _lire_logs_recents()
        env = _env_local()

        # 1 & 2. Extraire l'erreur précise et identifier le logiciel/module
        diag_raw = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": MODELE,
            "reasoning_effort": "none",
            "max_tokens": 260,
            "temperature": 0.1,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": (
                        f"Identifie l'erreur technique à partir de la demande '{demande}', de l'écran actif et des logs :\n{logs}\n"
                        f"Environnement cible : {env}.\n"
                        'Renvoie UNIQUEMENT un JSON valide : {"logiciel": "...", "erreur_exacte": "...", "requete_doc": "mots cles documentation"}. /no_think'
                    )},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_ecran}"}}
                ]
            }]
        }, timeout=35).json()["choices"][0]["message"]["content"]
        diag_raw = re.sub(r"<think>.*?</think>", "", diag_raw, flags=re.DOTALL).strip()
        m = re.search(r"\{.*\}", diag_raw, flags=re.DOTALL)
        infos = json.loads(m.group(0)) if m else {"logiciel": "Python / Windows", "erreur_exacte": demande, "requete_doc": demande}

        # 3. Rechercher documentation fiable
        doc_web = _rechercher_doc_web(infos.get("requete_doc", demande))

        # 4. Comparer plusieurs solutions adaptées à l'environnement et générer un test sandbox
        comp_raw = requests.post("http://localhost:1234/v1/chat/completions", json={
            "model": MODELE,
            "reasoning_effort": "none",
            "max_tokens": 900,
            "temperature": 0.25,
            "messages": [{
                "role": "user",
                "content": (
                    f"Tu es un ingénieur logiciel senior. Environnement réel : {env}.\n"
                    f"Logiciel : {infos.get('logiciel')} | Erreur : {infos.get('erreur_exacte')}.\n"
                    f"Documentation trouvée :\n{doc_web}\n\n"
                    "Compare 2 solutions possibles, choisis la plus fiable pour Python 3.13 sur Windows 11, et fournis un court script Python autonome de vérification (sans supprimer de fichiers).\n"
                    'Renvoie UNIQUEMENT un JSON valide : {"comparaison": "texte comparatif des 2 solutions", "solution_retenue": "explication claire du correctif", "resume_vocal": "explication en 2 phrases courtes pour Virus", "code_test_sandbox": "code python de verification"}. /no_think'
                )
            }]
        }, timeout=50).json()["choices"][0]["message"]["content"]
        comp_raw = re.sub(r"<think>.*?</think>", "", comp_raw, flags=re.DOTALL).strip()
        m2 = re.search(r"\{.*\}", comp_raw, flags=re.DOTALL)
        sol = json.loads(m2.group(0)) if m2 else {}

        # 5. Tester le correctif dans le bac à sable sécurisé
        ok_test, msg_test = _tester_en_sandbox(sol.get("code_test_sandbox", ""))

        # 6. Sauvegarder la fiche technique sur le Bureau et mémoriser la solution
        rapport = (
            f"RAPPORT D'INGÉNIERIE JARVIS\n{'='*40}\n"
            f"ENVIRONNEMENT : {env}\n"
            f"LOGICIEL IDENTIFIÉ : {infos.get('logiciel')}\n"
            f"ERREUR ANALYSÉE : {infos.get('erreur_exacte')}\n\n"
            f"1. COMPARAISON DES SOLUTIONS :\n{sol.get('comparaison', '')}\n\n"
            f"2. SOLUTION RETENUE POUR TON ENVIRONNEMENT :\n{sol.get('solution_retenue', '')}\n\n"
            f"3. VÉRIFICATION EN BAC À SABLE (SANDBOX) :\nStatut : {'VALIDÉ' if ok_test else 'À VÉRIFIER MANUELLEMENT'} — {msg_test}\n"
        )
        fiche = os.path.join(BUREAU, "Correctif_Technique_Jarvis.txt")
        with open(fiche, "w", encoding="utf-8") as f:
            f.write(rapport)
        subprocess.Popen(["notepad.exe", fiche])

        if ok_test:
            apprendre_fait(f"Solution validée pour {infos.get('logiciel')} ({infos.get('erreur_exacte')[:60]}) : {sol.get('solution_retenue', '')[:120]}", categorie="technique")
        enregistrer_episode(f"Analyse technique sur {infos.get('logiciel')} ({'validée en sandbox' if ok_test else 'rapport généré'})")

        statut_vocal = "J'ai testé le correctif en bac à sable et il fonctionne." if ok_test else "J'ai préparé le comparatif des solutions dans le Bloc-notes."
        parler(f"{sol.get('resume_vocal', 'Analyse terminée Virus.')} {statut_vocal}")
        return bool(ok_test)
    except Exception:
        parler("Je n'ai pas pu terminer la recherche technique, vérifie que LM Studio est bien actif, Virus.")
        return False



# ----------------------------------------------------------------------------
# BOUCLE DE REPARATION : on teste dans un bac a sable, essai apres essai, jusqu'a une solution qui MARCHE ;
# seulement alors elle est appliquee sur le vrai PC. Jamais de commande libre : actions d'un catalogue sur.
# ----------------------------------------------------------------------------
ACTIONS_SURES = ("fermer", "directx", "nvidia", "memoire", "audio", "python_module", "commande", "aucune")

# Commandes Windows : 3 niveaux. "connue" = appliquee seule ; "a_confirmer" = Virus doit dire oui ; "bloquee" = jamais.
_CONNUES = (r"^ipconfig /flushdns$", r"^clear-dnsclientcache$", r"^sfc /verifyonly$",
            r"^dism /online /cleanup-image /(checkhealth|scanhealth)$",
            r"^restart-service (-name )?(audiosrv|spooler|bits)$")
_BLOQUES = (r"\bdel\b", r"\berase\b", r"\brm\b", r"delete", r"remove-", r"\brmdir\b", r"\brd\b", r"\bformat\b",
            r"\breg\b", r"regedit", r"hklm", r"hkcu", r"set-itemproperty", r"new-itemproperty", r"bcdedit", r"diskpart",
            r"shutdown", r"restart-computer", r"stop-computer", r"net user", r"net localgroup", r"takeown", r"icacls", r"cacls",
            r"invoke-", r"\biex\b", r"\biwr\b", r"\bcurl\b", r"\bwget\b", r"downloadstring", r"downloadfile",
            r"start-bitstransfer", r"-enc\b", r"encodedcommand", r"taskkill", r"stop-process", r"\bsc\b", r"schtasks",
            r"set-executionpolicy", r"disable-", r"uninstall", r"msiexec", r"cipher", r"vssadmin", r"wmic", r"users\\",
            r"documents", r"desktop", r"bureau", r"appdata", r"start-process", r"powershell", r"\bcmd\b", r"\bmove\b",
            r"\bren\b", r"set-content", r"out-file", r"add-content", r"new-item", r"copy-item", r"\bcopy\b", r"\bxcopy\b",
            r"\bmklink\b", r"\bnet\b", r"\bnetsh\b")


def _verifier_commande(cmd):
    c = (cmd or "").strip()
    if not c or len(c) > 200 or "\n" in c:
        return "bloquee", "commande vide ou trop longue"
    if re.search(r"[;&|<>`$^]", c):
        return "bloquee", "caractères de chaînage interdits"
    bas = re.sub(r"\s+", " ", c.lower())
    for m in _BLOQUES:
        if re.search(m, bas):
            return "bloquee", "mot interdit"
    for m in _CONNUES:
        if re.match(m, bas):
            return "connue", ""
    return "a_confirmer", ""


def _llm_json(contenu, max_tokens, timeout):
    r = requests.post("http://localhost:1234/v1/chat/completions", json={
        "model": MODELE, "reasoning_effort": "none", "max_tokens": max_tokens, "temperature": 0.25,
        "messages": [{"role": "user", "content": contenu}]
    }, timeout=timeout).json()["choices"][0]["message"]["content"]
    r = re.sub(r"<think>.*?</think>", "", r, flags=re.DOTALL).strip()
    m = re.search(r"\{.*\}", r, flags=re.DOTALL)
    return json.loads(m.group(0)) if m else {}


def _tester_module_pip_en_sandbox(nom):
    """Installe le module dans un dossier temporaire (pas dans le vrai Python) et verifie qu'il s'importe."""
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{2,40}", nom or ""):
        return False, "Nom de module invalide."
    with tempfile.TemporaryDirectory(prefix="jarvis_pip_") as tmp:
        p = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--target", tmp, nom],
                           capture_output=True, text=True, timeout=180, creationflags=0x08000000)
        if p.returncode != 0:
            return False, "Installation de test impossible : " + p.stderr.strip()[-150:]
        mod = nom.replace("-", "_").split("==")[0]
        t = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, r'%s'); import %s" % (tmp, mod)],
                           capture_output=True, text=True, timeout=60, creationflags=0x08000000)
        return (t.returncode == 0), ("Module installable et importable en bac a sable." if t.returncode == 0
                                      else "Import impossible : " + t.stderr.strip()[-150:])


DERNIERS_ECHECS = []


DEBUG_GEMINI = r"{{INSTALL}}\debug_gemini"      # .txt et .png ecrits si Gemini ne repond pas
PROFIL_GEMINI = r"{{INSTALL}}\profil_gemini"   # navigateur propre a Jarvis (connexion faite une fois)
DEBUG_MISTRAL = r"{{INSTALL}}\debug_mistral"
PROFIL_MISTRAL = r"{{INSTALL}}\profil_mistral"   # 2e IA en ligne, utilisee si Gemini echoue
SEL_GEMINI = ('rich-textarea div[contenteditable="true"], div.ql-editor[contenteditable="true"], '
              'div[role="textbox"][contenteditable="true"]')
SEL_MISTRAL = 'textarea, div[contenteditable="true"], div[role="textbox"]'
IA_UTILISEE = "Gemini"      # nom de l'IA qui vient de repondre (pour que Jarvis le dise a Virus)


def _ias_supplementaires():
    """IA en ligne ajoutees par la personne (ChatGPT, Copilot...) : liste dans reglages_assistant.json, cle "ia_en_ligne".
    Chaque IA a son navigateur a part (dossier profil_<nom>) ou la personne s'est connectee avec son propre compte."""
    racine = os.path.dirname(PROFIL_GEMINI)
    res = []
    try:
        import json
        with open(os.path.join(racine, "reglages_assistant.json"), encoding="utf-8") as f:
            liste = json.load(f).get("ia_en_ligne") or []
        for e in liste:
            nom = str(e.get("nom", "")).strip()
            url = str(e.get("url", "")).strip()
            if not nom or not url.startswith("http"):
                continue
            slug = re.sub(r"[^a-z0-9]+", "", nom.lower()) or "ia"
            res.append({"nom": nom, "cle": nom.lower(), "url": url,
                        "profil": os.path.join(racine, "profil_" + slug), "debug": os.path.join(racine, "debug_" + slug)})
    except Exception:
        pass
    return res


def gemini_disponible():
    """Vrai si le navigateur de Jarvis est installe (Playwright) et si le dossier de connexion existe."""
    try:
        import playwright.sync_api  # noqa: F401
    except Exception:
        return False
    return os.path.isdir(PROFIL_GEMINI) or os.path.isdir(PROFIL_MISTRAL) or any(os.path.isdir(i["profil"]) for i in _ias_supplementaires())


def _extraire_json_gemini(txt, final=False):
    """Prend la DERNIERE reponse valide entre DEBUT_JSON et FIN_JSON (l'exemple de la question est ignore)."""
    for m in reversed(list(re.finditer(r"DEBUT_JSON(.*?)FIN_JSON", txt or "", flags=re.DOTALL))):
        bloc = m.group(1)
        i, j = bloc.find("{"), bloc.rfind("}")
        if i < 0 or j <= i:
            continue
        try:
            d = json.loads(bloc[i:j + 1], strict=False)
        except Exception:
            continue
        if isinstance(d, dict) and str(d.get("action", "")).strip().lower() in ACTIONS_SURES:
            return d
    return None


def _debug_gemini(page, raison, chemin=None):
    """Garde une trace de ce que voyait Jarvis (texte de la page + capture), pour comprendre un echec."""
    chemin = chemin or DEBUG_GEMINI
    try:
        txt = page.inner_text("body")
        with open(chemin + ".txt", "w", encoding="utf-8") as f:
            f.write("RAISON : %s\nADRESSE : %s\nTITRE : %s\n\n--- DEBUT DE LA PAGE ---\n%s\n\n--- FIN DE LA PAGE ---\n%s\n" % (
                raison, page.url, page.title(), txt[:1500], txt[-2500:]))
        page.screenshot(path=chemin + ".png")
    except Exception:
        pass


def _gemini_navigateur(question, extraire, url="https://gemini.google.com/app", profil=None, cache=False, delai=150, relance=None,
                       champ_sel=None, debug=None, couper=False):
    """Envoie `question` a Gemini avec le navigateur propre a Jarvis (compte gratuit deja connecte) et attend une
    reponse dont `extraire(texte_de_la_page)` renvoie quelque chose. Texte seulement, jamais d'ecran ;
    n'utilise ni la souris ni le clavier de Virus."""
    from playwright.sync_api import sync_playwright
    args = ["--disable-blink-features=AutomationControlled", "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
            "--disable-features=CalculateNativeWinOcclusion"]
    if not cache:
        args += ["--window-size=760,560", "--window-position=40,40"]     # petite fenetre visible : une page cachee ne repond pas
    with sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(
                profil or PROFIL_GEMINI, channel="chrome", headless=cache, args=args,
                ignore_default_args=["--enable-automation"], no_viewport=True)
        except Exception as e:
            raise RuntimeError("navigateur de Jarvis impossible à ouvrir (fenêtre de connexion encore ouverte ?) : %s" % str(e)[:100])
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            champ = page.locator(champ_sel or SEL_GEMINI).first
            try:
                champ.wait_for(state="visible", timeout=30000)
            except Exception:
                _debug_gemini(page, "champ de saisie introuvable", debug)
                raise RuntimeError("l'IA en ligne n'est pas connectée (champ de saisie introuvable)")
            champ.click()
            champ.fill(question)
            time.sleep(0.8)
            page.keyboard.press("Enter")
            time.sleep(3)
            try:        # si le texte est toujours dans le champ, Entree n'a pas envoye : on clique sur le bouton Envoyer
                if len((champ.inner_text() or "").strip()) > 20:
                    page.locator('button[aria-label*="Envoyer"], button[aria-label*="Send"], button.send-button').first.click(timeout=3000)
            except Exception:
                pass
            mots = re.sub(r"\s+", " ", question.strip())[-40:].split(" ")      # fin de NOTRE question : la reponse vient apres
            motif_fin = r"\s+".join(re.escape(m) for m in mots if m)
            t0 = time.time()
            precedent, stable, relance_faite = None, 0, False
            while time.time() - t0 < delai:
                time.sleep(3)
                txt = page.inner_text("body")
                stable = stable + 1 if txt == precedent else 0
                precedent = txt
                vu, final = txt, stable >= 2
                if couper:      # on ne lit que ce qui suit notre question (elle contient deja les mots-balises)
                    fins = list(re.finditer(motif_fin, txt))
                    if fins:
                        vu = txt[fins[-1].end():]
                        if not vu.strip():
                            continue
                    else:
                        final = False       # question repliee par la page : on n'accepte que du code complet (FIN_CODE present)
                res = extraire(vu, final)      # stable 2 fois de suite = l'IA a fini d'ecrire
                if res:
                    return res
                if relance and not relance_faite and stable >= 4 and (couper or "Gemini a dit" in txt):
                    # Gemini a fini sa reponse mais sans le contenu attendu : on lui redemande UNE fois, dans la meme conversation
                    relance_faite = True
                    try:
                        champ.click()
                        champ.fill(relance)
                        time.sleep(0.8)
                        page.keyboard.press("Enter")
                        time.sleep(3)
                        if len((champ.inner_text() or "").strip()) > 20:
                            page.locator('button[aria-label*="Envoyer"], button[aria-label*="Send"], button.send-button').first.click(timeout=3000)
                    except Exception:
                        pass
                    precedent, stable = None, 0
                    delai += 75
            _debug_gemini(page, "pas de reponse exploitable", debug)
            raise RuntimeError("l'IA en ligne n'a pas répondu à temps (voir debug_gemini.txt / debug_mistral.txt)")
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def _demander_ia(question, extraire, relance=None, ordre=("gemini", "mistral", "*"), question_mistral=None, **kw):
    """Essaie Gemini d'abord ; s'il echoue (pas de reponse, reponse a moitie, pas connecte), essaie Mistral.
    Memorise dans IA_UTILISEE laquelle a repondu."""
    global IA_UTILISEE
    erreurs = []
    if "gemini" in ordre and os.path.isdir(PROFIL_GEMINI):
        try:
            res = _gemini_navigateur(question, extraire, relance=relance, **kw)
            IA_UTILISEE = "Gemini"
            return res
        except Exception as e:
            erreurs.append("Gemini : " + str(e)[:150])
    if "mistral" in ordre and os.path.isdir(PROFIL_MISTRAL):
        try:
            res = _gemini_navigateur(question_mistral or question, extraire, url="https://chat.mistral.ai/chat", profil=PROFIL_MISTRAL,
                                     champ_sel=SEL_MISTRAL, debug=DEBUG_MISTRAL, couper=True, relance=relance, **kw)
            IA_UTILISEE = "Mistral"
            return res
        except Exception as e:
            erreurs.append("Mistral : " + str(e)[:150])
    for ia in _ias_supplementaires():      # IA ajoutees par la personne : essayees en dernier ("*") ou si elle en impose une
        if ("*" in ordre or ia["cle"] in ordre) and os.path.isdir(ia["profil"]):
            try:
                res = _gemini_navigateur(question_mistral or question, extraire, url=ia["url"], profil=ia["profil"],
                                         champ_sel=SEL_MISTRAL, debug=ia["debug"], couper=True, relance=relance, **kw)
                IA_UTILISEE = ia["nom"]
                return res
            except Exception as e:
                erreurs.append("%s : %s" % (ia["nom"], str(e)[:150]))
    raise RuntimeError(" | ".join(erreurs) or "aucune IA en ligne n'est connectée")


def _gemini_json(texte, **kw):
    """Reparation d'erreur : renvoie le JSON {cause, solution, action, ...} donne par Gemini."""
    question = texte.replace(" /no_think", "") + (
        "\nRéponds uniquement avec le JSON placé entre les deux mots DEBUT_JSON et FIN_JSON, sans rien d'autre. "
        "Le champ code_test doit tenir sur une seule ligne (utilise \\n pour les retours à la ligne)."
    )
    return _demander_ia(question, _extraire_json_gemini, **kw)


def _nettoyer_bloc_code(bloc):
    bloc = bloc.strip("\r\n")
    bloc = re.sub(r"^\s*```[\w#+\-]*\s*\n", "", bloc)
    bloc = re.sub(r"\n\s*```\s*$", "", bloc)
    # boutons de l'interface colles au milieu du code (ex. Mistral : une ligne "text" puis une ligne "Copier")
    bloc = re.sub(r"(?im)^[ \t]*(?:[a-z#+\-]{1,12}[ \t]*\n[ \t]*)?(?:copier(?: le code)?|copy(?: code)?)[ \t]*$\n?", "", bloc)
    lignes = bloc.split("\n")
    while lignes and re.fullmatch(r"\s*(copier( le code)?|copy( code)?|code|[a-z#+]{1,12})\s*", lignes[0].lower() or " "):
        lignes.pop(0)       # etiquettes d'interface ("HTML", "Copier le code") parfois collees au debut
    return "\n".join(lignes).strip("\n")


def _extraire_code_gemini(txt, final=False):
    """Derniere reponse entre DEBUT_CODE et FIN_CODE (l'exemple de la question est trop court pour compter).
    Si Gemini a fini d'ecrire (final) mais a oublie FIN_CODE, on prend tout jusqu'a la fin de sa reponse."""
    txt = txt or ""
    for m in reversed(list(re.finditer(r"DEBUT_CODE((?:(?!DEBUT_CODE).)*?)FIN_CODE", txt, flags=re.DOTALL))):
        bloc = _nettoyer_bloc_code(m.group(1))
        if len(bloc) >= 20:
            return bloc
    if final:
        i = txt.rfind("DEBUT_CODE")
        if i >= 0 and txt.rfind("Gemini a dit") < i:        # c'est bien dans la reponse de Gemini, pas dans notre question
            reste = txt[i + len("DEBUT_CODE"):]
            reste = re.split(r"\n\s*(Gemini est une IA|Votre confidentialit|S'ouvre dans une nouvelle fen)", reste)[0]
            reste = re.split(r"FIN_CODE", reste)[0]
            bloc = _nettoyer_bloc_code(reste)
            if len(bloc) >= 20:
                return bloc
        # l'IA a oublie DEBUT_CODE (Mistral le fait) mais a mis FIN_CODE : le code est entre la lecon et FIN_CODE
        j = txt.rfind("FIN_CODE")
        a = txt.rfind("Gemini a dit")
        if j >= 0:
            debut = max(txt.rfind("FIN_LECON", 0, j), txt.rfind("DEBUT_CODE", 0, j))
            if debut >= 0 and debut > a:
                debut += len("FIN_LECON") if txt.startswith("FIN_LECON", debut) else len("DEBUT_CODE")
                bloc = _nettoyer_bloc_code(txt[debut:j])
                if len(bloc) >= 20 and "\n" in bloc:
                    return bloc
    return None


def _extraire_code_et_lecon(txt, final=False):
    """Renvoie (code, lecon) quand la reponse contient le code corrige ; la lecon (une phrase) est facultative."""
    code = _extraire_code_gemini(txt, final)
    if not code:
        return None
    lecon = ""
    for m in reversed(list(re.finditer(r"DEBUT_LECON(.*?)FIN_LECON", txt or "", flags=re.DOTALL))):
        t = re.sub(r"\s+", " ", m.group(1)).strip(" -:\"«»")
        if len(t) >= 12:
            lecon = t[:200]
            break
    return code, lecon


def relire_code_gemini(nom_langage, demande, code, ia=None, **kw):
    """Gemini relit le code ecrit par le petit modele. Renvoie (code_corrige, lecon_en_une_phrase). Le code n'est JAMAIS lance."""
    question = (
        "Tu es un relecteur de code expert en %s. Voici la demande d'origine : « %s ».\n"
        "Voici le code écrit par un petit modèle :\n\n%s\n\n"
        "Corrige les erreurs et les bugs sans changer ce que le programme doit faire. "
        "Renvoie le fichier COMPLET, de la première à la dernière ligne, y compris toutes les parties qui ne changent pas : "
        "ta réponse remplacera mon fichier entier, donc ne renvoie jamais seulement un morceau. "
        "D'abord, écris en UNE phrase courte, en français, la règle à retenir pour ne pas refaire l'erreur principale "
        "(par exemple : ne jamais redéfinir une fonction existante), placée entre les deux mots DEBUT_LECON et FIN_LECON. "
        "Ensuite, écris le code complet corrigé, brut, placé entre les deux mots DEBUT_CODE et FIN_CODE "
        "(termine bien par le mot FIN_CODE), sans autre explication." % (nom_langage, demande[:300], code[:6000])
    )
    relance = ("Ta réponse s'est arrêtée avant le code. Renvoie maintenant le fichier complet corrigé, "
               "avec les mêmes balises de début et de fin que dans ma demande, sans autre explication.")
    if ia:
        kw["ordre"] = (ia.lower(),)      # IA imposee par Virus (ex. "mistral")
    q_mistral = question + " Place le code complet dans UN SEUL bloc de code (entre trois accents graves), sans le couper en plusieurs morceaux."
    return _demander_ia(question, _extraire_code_et_lecon, relance=relance, question_mistral=q_mistral, **kw)


FICHIER_LECONS = r"{{INSTALL}}\lecons_code.txt"


def noter_lecon(langage, lecon, fichier=None):
    """Ajoute une lecon (sans doublon, 30 maximum) au carnet de lecons de Jarvis."""
    fichier = fichier or FICHIER_LECONS
    ligne = "[%s] %s" % (langage, re.sub(r"\s+", " ", lecon).strip()[:200])
    try:
        lignes = open(fichier, encoding="utf-8").read().splitlines() if os.path.isfile(fichier) else []
    except Exception:
        lignes = []
    if ligne.lower() in [l.lower() for l in lignes]:
        return False
    lignes = (lignes + [ligne])[-30:]
    with open(fichier, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes) + "\n")
    return True


def lire_lecons(langage, fichier=None, maxi=8):
    """Lecons utiles pour ce langage (les plus recentes d'abord retenues)."""
    fichier = fichier or FICHIER_LECONS
    try:
        lignes = open(fichier, encoding="utf-8").read().splitlines()
    except Exception:
        return []
    ok = [l.split("] ", 1)[1] for l in lignes if l.startswith("[%s] " % langage)]
    return ok[-maxi:]


def boucle_reparation(desc, err_obj, parler, appliquer_fn, apres_capture=None, essais_max=4, budget_s=420, en_ligne=False, confirmer_fn=None):
    """Renvoie (reussi: bool, resume: str). appliquer_fn(err_obj_modifie, desc) -> message parle."""
    t0 = time.time()
    try:
        b64 = None if en_ligne else _capturer_ecran_b64()
    except Exception:
        b64 = None
    if apres_capture:
        try:
            apres_capture()          # la preuve (capture d'ecran) est prise : on peut fermer la fenetre d'erreur
        except Exception:
            pass
    logs = "(non envoyés)" if en_ligne else _lire_logs_recents()
    env = _env_local()
    echecs = list(DERNIERS_ECHECS) if en_ligne else []
    derniere = {}
    for n in range(1, essais_max + 1):
        if time.time() - t0 > budget_s:
            break
        if n > 1:
            parler("Essai %d sur %d, Virus." % (n, essais_max))
        texte = (
            f"Tu es un ingénieur système prudent. Environnement : {env}.\n"
            f"Une fenêtre d'erreur Windows s'est affichée avec ce titre : '{desc}'. Catégorie probable : {err_obj.get('nom')}.\n"
            f"Logs récents :\n{logs}\n"
            + ("Essais précédents qui ont ÉCHOUÉ (propose autre chose) :\n" + "\n".join(echecs) + "\n" if echecs else "")
            + "Choisis UNE action parmi : fermer, directx, nvidia, memoire, audio, python_module, commande, aucune. "
              "(directx/nvidia = purge du cache graphique, audio = relance du service audio, python_module = installer un module Python manquant, "
              "commande = UNE seule commande Windows PowerShell sur une ligne, écrite dans le champ commande, sans ; & | > $ ni suppression, "
              "ni registre, ni téléchargement, ni modification de fichiers personnels). "
              "Donne aussi un petit script Python de VÉRIFICATION (sans rien supprimer) qui doit réussir si la solution est bonne.\n"
              'Réponds UNIQUEMENT en JSON : {"cause": "...", "solution": "...", "action": "...", "module": "nom pip ou vide", "commande": "ou vide", "code_test": "..."} /no_think'
        )
        try:
            if n == 1 and b64:
                contenu = [{"type": "text", "text": texte},
                           {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]
            else:
                contenu = texte
            sol = _gemini_json(texte) if en_ligne else _llm_json(contenu, 700, 90)
        except Exception as e:
            echecs.append("Essai %d : le modèle n'a pas répondu (%s)" % (n, str(e)[:80]))
            continue
        action = str(sol.get("action", "aucune")).strip().lower()
        if action not in ACTIONS_SURES:
            action = "aucune"
        derniere = sol
        statut_cmd = ""
        if action == "commande":
            cmd = str(sol.get("commande", "")).strip()
            statut_cmd, motif = _verifier_commande(cmd)
            if statut_cmd == "bloquee":
                echecs.append("Essai %d : commande refusée par sécurité (%s) : %s" % (n, motif, cmd[:80]))
                continue
        # un module ne doit etre installe que s'il est vraiment cite dans l'erreur ou les logs (sinon c'est une idee sans rapport)
        if action == "python_module":
            mod_nom = re.split(r"[=<>\[ ]", str(sol.get("module", "")).strip())[0].lower()
            if not mod_nom or mod_nom not in (str(desc) + " " + str(logs)).lower():
                echecs.append("Essai %d : le module '%s' n'est cite nulle part dans l'erreur, solution sans rapport" % (n, mod_nom[:40]))
                continue
        # --- test en bac a sable ---
        if action == "python_module":
            ok, msg = _tester_module_pip_en_sandbox(str(sol.get("module", "")).strip())
        else:
            ok, msg = _tester_en_sandbox(sol.get("code_test", ""))
        if not ok:
            echecs.append("Essai %d : solution '%s' (action %s) -> échec du test : %s" % (n, str(sol.get("solution", ""))[:100], action, msg[:140]))
            continue
        # --- le test est bon : on applique sur le vrai PC ---
        try:
            if action == "python_module":
                mod = str(sol.get("module", "")).strip()
                p = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", mod], capture_output=True, text=True,
                                   timeout=240, creationflags=0x08000000)
                if p.returncode != 0:
                    echecs.append("Essai %d : installation réelle impossible : %s" % (n, p.stderr.strip()[-120:]))
                    continue
                message = "J'ai installé le module %s." % mod
            elif action == "commande":
                if statut_cmd == "a_confirmer":
                    if confirmer_fn is None:
                        echecs.append("Essai %d : commande à confirmer mais aucune confirmation possible" % n)
                        continue
                    _ecrire_fiche(desc, env, sol, echecs, False, msg)       # la commande exacte est lisible sur le bureau
                    if not confirmer_fn("Le test en bac à sable est réussi, Virus. Je peux appliquer cette solution sur ton PC : %s. "
                                        "La commande exacte est écrite dans la fiche sur ton bureau. Tu dis oui ou non ?"
                                        % str(sol.get("solution", ""))[:160]):
                        return False, "Tu as refusé la commande, je n'ai rien modifié."
                p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", str(sol.get("commande", "")).strip()],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=180, creationflags=0x08000000)
                if p.returncode != 0:
                    echecs.append("Essai %d : la commande a échoué sur le PC : %s" % (n, (p.stderr or p.stdout).strip()[-120:]))
                    continue
                message = "J'ai appliqué la commande."
            else:
                e2 = dict(err_obj)
                e2["action"] = "fermer" if action == "aucune" else action
                message = appliquer_fn(e2, desc)
        except Exception as e:
            echecs.append("Essai %d : application impossible : %s" % (n, str(e)[:100]))
            continue
        _ecrire_fiche(desc, env, derniere, echecs, True, msg)
        try:
            apprendre_fait("Solution validée pour l'erreur '%s' : %s" % (desc[:50], str(sol.get("solution", ""))[:120]), categorie="technique")
        except Exception:
            pass
        return True, "%s %s" % (message, str(sol.get("solution", ""))[:160])
    if not en_ligne:
        DERNIERS_ECHECS[:] = echecs
    _ecrire_fiche(desc, env, derniere, echecs, False, "")
    return False, "Aucune solution n'a passé le test en bac à sable."


def _ecrire_fiche(desc, env, sol, echecs, reussi, msg_test):
    try:
        txt = ("RAPPORT JARVIS\n" + "=" * 40 + "\nERREUR : %s\nENVIRONNEMENT : %s\nRÉSULTAT : %s\n\n" % (desc, env, "RÉUSSI" if reussi else "ÉCHEC")
               + "CAUSE : %s\nSOLUTION : %s\nCOMMANDE PROPOSÉE : %s\nTEST BAC À SABLE : %s\n\nESSAIS RATÉS :\n%s\n" % (
                   sol.get("cause", ""), sol.get("solution", ""), sol.get("commande", "") or "aucune", msg_test, "\n".join(echecs) or "aucun"))
        with open(os.path.join(BUREAU, "Correctif_Technique_Jarvis.txt"), "w", encoding="utf-8") as f:
            f.write(txt)
    except Exception:
        pass
