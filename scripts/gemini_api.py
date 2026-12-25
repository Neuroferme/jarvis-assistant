# -*- coding: utf-8 -*-
import os, re, json, time, shutil, tempfile, subprocess, urllib.request, urllib.error
try:
    import winreg
except ImportError:
    winreg = None

_DERNIER_APPEL = 0.0
_HISTORIQUE = []

def _lire_cle_api():
    cle = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if cle:
        return cle
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as k:
                val, _ = winreg.QueryValueEx(k, "GEMINI_API_KEY")
                if val:
                    os.environ["GEMINI_API_KEY"] = str(val).strip()
                    return os.environ["GEMINI_API_KEY"]
        except Exception:
            pass
    try:
        import sys as _s
        _d = os.path.dirname(os.path.abspath(__file__))
        if _d not in _s.path:
            _s.path.insert(0, _d)
        import gemini_cle as _gc
        cle = (_gc.lire_cle() or "").strip()
        if cle:
            return cle
    except Exception:
        pass
    return ""

def _lire_logs_recents(n=10):
    try:
        with open(r"{{INSTALL}}\jarvis_log.txt", "r", encoding="utf-8", errors="ignore") as f:
            return "".join(f.readlines()[-n:]).strip()
    except Exception:
        return ""

_VILLE_CACHE = {}

def _reglages_perso():
    """(prenom, ville) d'apres reglages_assistant.json (a la racine de l'installation). Sans fichier : Virus, sans ville."""
    try:
        f = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reglages_assistant.json")
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        nom = str(d.get("nom_utilisateur", "") or "").strip() or "Virus"
        v = d.get("ville", "")
        if isinstance(v, dict):          # l'installateur ecrit {"nom": ..., "lat": ..., "lon": ...}
            v = v.get("nom", "")
        ville = str(v or "").split(",")[0].strip()
        return nom, ville
    except Exception:
        return "Virus", ""

def _ville_meteo():
    """(nom de ville, latitude, longitude) ou None. Virus sans ville enregistree : Hautmont. Les autres : leur ville, sinon None."""
    nom, ville = _reglages_perso()
    try:      # ville ecrite par l'installateur, avec ses coordonnees : pas besoin de la chercher sur Internet
        f = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reglages_assistant.json")
        with open(f, encoding="utf-8") as fh:
            _v = json.load(fh).get("ville")
        if isinstance(_v, dict) and _v.get("lat") is not None and _v.get("lon") is not None and str(_v.get("nom", "")).strip():
            return (str(_v["nom"]).strip(), float(_v["lat"]), float(_v["lon"]))
    except Exception:
        pass
    if not ville:
        return ("Hautmont", 50.248, 3.924) if nom == "Virus" else None
    if ville.lower() == "hautmont":
        return ("Hautmont", 50.248, 3.924)
    if ville in _VILLE_CACHE:
        return _VILLE_CACHE[ville]
    try:
        import urllib.parse
        dom = "geocoding-api." + "open-" + "meteo" + ".com"
        u = f"https://{dom}/v1/search?name={urllib.parse.quote(ville)}&count=5&language=fr&format=json"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(u, timeout=6) as r:
            res = json.loads(r.read().decode("utf-8")).get("results") or []
        if res:
            ch = next((x for x in res if x.get("country_code") == "FR"), res[0])
            _VILLE_CACHE[ville] = (ville, float(ch["latitude"]), float(ch["longitude"]))
            return _VILLE_CACHE[ville]
    except Exception:
        pass
    return None

def _meteo_directe_hautmont():
    try:
        _v = _ville_meteo()
        if not _v:
            return ""
        dom = "api." + "open-" + "meteo" + ".com"
        u = f"https://{dom}/v1/forecast?latitude={_v[1]}&longitude={_v[2]}&current=temperature_2m,wind_speed_10m&hourly=temperature_2m,precipitation_probability&timezone=Europe%2FParis&forecast_days=2"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(u, timeout=6) as r:
            d = json.loads(r.read().decode("utf-8"))
        cur = d.get("current", {})
        h = d.get("hourly", {})
        times = h.get("time", [])
        temps = h.get("temperature_2m", [])
        pluie = h.get("precipitation_probability", [])
        t_now = str(round(float(cur.get("temperature_2m", 0)), 1)).replace(".", ",")
        v_now = int(round(float(cur.get("wind_speed_10m", 0))))
        noms_heures = {"T07:00": "7 heures", "T09:00": "9 heures", "T12:00": "midi", "T15:00": "15 heures"}
        extraits = [f"Actuellement à {_v[0]}, il fait {t_now} degrés avec un vent à {v_now} kilomètres heure."]
        for idx, ts in enumerate(times[24:], start=24):
            for suffixe, libelle in noms_heures.items():
                if ts.endswith(suffixe):
                    t_h = str(round(float(temps[idx]), 1)).replace(".", ",")
                    p_h = int(round(float(pluie[idx])))
                    extraits.append(f"Demain à {libelle}, {t_h} degrés avec {p_h} pour cent de risque de pluie.")
        return " ".join(extraits)
    except Exception:
        return ""

def _recherche_web_ddgs(requete, log_fn=None):
    if re.search(r"\b(météo|meteo|température|temperature|temps qu'il fait|pluie|prévisions|previsions|quel temps)\b", requete, re.I):
        m_txt = _meteo_directe_hautmont()
        if m_txt:
            return m_txt
    try:
        from ddgs import DDGS
    except Exception:
        try:
            from duckduckgo_search import DDGS
        except Exception as e:
            if log_fn:
                log_fn("DDGS indisponible :", str(e))
            return ""
    try:
        q_web = re.sub(r"\bhaumont\b", "Hautmont", requete, flags=re.I)
        _nb_res = 5
        if re.search(r"\b(cin[ée]mas?|films?\s+(?:à|a)\s+l'affiche|s[ée]ances?)\b", q_web, re.I):
            q_web += " séances aujourd'hui horaires allociné"          # cinema : on vise les horaires, pas les articles
            if not re.search(r"\b(hautmont|maubeuge)\b", q_web, re.I):
                q_web += " Hautmont Maubeuge"
            _nb_res = 8
        if re.search(r"\b(m[ée]t[ée]o|temp[ée]rature|temps qu'il fait|pluie|pr[ée]visions)\b", q_web, re.I) and not re.search(r"\bhautmont\b", q_web, re.I):
            _n2, _v2 = _reglages_perso()
            _v2 = _v2 or ("Hautmont" if _n2 == "Virus" else "")
            if _v2:
                q_web += " " + _v2 + " France"
        _essais = [q_web]
        if _nb_res == 8:                  # cinema : si la recherche chargee ne donne rien, on retente avec des phrases simples
            _essais += ["cinéma Maubeuge films à l'affiche", "séances cinéma Maubeuge aujourd'hui", "programme cinéma Maubeuge"]
        res = []
        for _qe in _essais:
            try:
                with DDGS() as ddgs:
                    res = list(ddgs.text(_qe, region="fr-fr", max_results=_nb_res))
            except Exception as _ee:
                res = []
                if log_fn:
                    log_fn("Recherche web : essai sans resultat (%s)" % _qe[:40], str(_ee)[:60])
            if res:
                break
        try:                              # retient les pages trouvees pour "ouvre la page"
            import sources_jarvis
            sources_jarvis.retenir([r.get("href") for r in res], requete)
        except Exception:
            pass
        return "\n".join(f"- {r.get('title','')} : {r.get('body','')}" for r in res if r.get("title") or r.get("body"))
    except Exception as e:
        if log_fn:
            log_fn("Erreur DDGS :", str(e))
        return ""
def _executer_ps_valide(cmd_ps, parler_fn, log_fn):
    try:
        dest = os.path.join(r"{{BACKUP}}", "Auto_" + time.strftime("%Y%m%d_%H%M%S"))
        shutil.copytree(r"{{INSTALL}}\scripts", dest, dirs_exist_ok=True)
    except Exception:
        pass
    parler_fn("J'exécute la commande, Virus.", debut=True)
    try:
        fd, ps1_path = tempfile.mkstemp(prefix="jarvis_cmd_", suffix=".ps1")
        with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
            f.write(cmd_ps)
        if re.search(r"ShowDialog|Application\.Run|System\.Windows", cmd_ps):
            subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path], creationflags=0x08000000)
            parler_fn("C'est lancé, Virus.")
            return
        res = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path], capture_output=True, text=True, timeout=30, creationflags=0x08000000)
        try:
            os.remove(ps1_path)
        except Exception:
            pass
        parler_fn("C'est fait, Virus." if res.returncode == 0 else "La commande a renvoyé une erreur, Virus.")
    except Exception as e:
        if log_fn:
            log_fn("Exception PS :", str(e))
        parler_fn("Impossible d'exécuter la commande, Virus.")

def _secours_local_4b(question, web_txt, parler_fn, nettoyer_fn=None):
    try:
        prompt_sys = "Tu es Jarvis. Résume en 2 phrases courtes orales en français les résultats Internet fournis. Ne dis jamais que tu n'as pas accès à Internet."
        contenu = question + ("\n\nRésultats Internet :\n" + web_txt if web_txt else "")
        payload = {
            "model": "qwen3.5-4b",
            "messages": [
                {"role": "system", "content": prompt_sys},
                {"role": "user", "content": contenu}
            ],
            "temperature": 0.3,
            "max_tokens": 220
        }
        req = urllib.request.Request(
            "http://127.0.0",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
        rep = d["choices"][0]["message"]["content"].strip()
        rep = re.sub(r"<think>.*?</think>", "", rep, flags=re.S).strip()
        if nettoyer_fn:
            rep = nettoyer_fn(rep)
        parler_fn(rep or "Je n'ai pas trouvé d'information précise sur le web, Virus.")
    except Exception:
        parler_fn("Ni Gemini ni le moteur local n'ont pu répondre pour l'instant, Virus.")

def demander_gemini_direct(question, parler_fn, nettoyer_fn=None, log_fn=None, a_confirmer=None):
    global _DERNIER_APPEL, _HISTORIQUE
    if isinstance(log_fn, dict) and a_confirmer is None:
        a_confirmer, log_fn = log_fn, None
    if time.time() - _DERNIER_APPEL < 3.0:
        return
    _DERNIER_APPEL = time.time()
    cle = _lire_cle_api()
    if not cle:
        parler_fn("Ma clé Gemini n'est pas encore enregistrée, Virus. Dis : mets ma clé Gemini.", debut=True)
        return
    q = (question or "").strip(" ,.!?;:")
    if not q:
        parler_fn("Quelle question veux-tu poser à Gemini, Virus ?", debut=True)
        return
    parler_fn("Je te dis ça tout de suite, Virus.", debut=True)
    web = ""
    est_cmd = bool(re.search(r"\bcommande\s+powershell\b", q, re.I))
    if est_cmd:
        sys_txt = 'Tu es l\'IA technique de Jarvis sur Windows 11. Réponds uniquement en JSON valide : {"explication": "1 phrase orale", "commande_ps": "code powershell complet"}. Pas de markdown ni de modification de Assistant-PC\\scripts.'
        gen_cfg = {"temperature": 0.2, "maxOutputTokens": 800, "responseMimeType": "application/json"}
        contents = [{"role": "user", "parts": [{"text": q}]}]
    else:
        web = _recherche_web_ddgs(q, log_fn=log_fn)
        if log_fn:
            log_fn("Recherche web DDGS :", "OK" if web else "vide")
        _n, _vl = _reglages_perso()
        sys_txt = "Tu es Jarvis, l'assistant vocal de " + _n + (" (" + _vl + ", France)" if _vl else (" (Hautmont, France)" if _n == "Virus" else "")) + ". Réponds en 2 à 4 phrases courtes orales, sans code, sans liste, sans markdown, sans parenthèse, sans URL. Ne te présente jamais, ne dis pas bonjour ni salut, ne dis jamais que tu es une IA, un renfort ou un modèle. Quand tu cites plusieurs titres (films, chansons, lieux), mets une virgule après chaque titre et fais une courte pause entre eux. Utilise en priorité les résultats Internet ci-dessous."
        extra = ("\n\nRésultats Internet en direct :\n" + web) if web else ""
        if re.search(r"\b(bug|erreur|plante|marche pas|coince|lent|log|micro|avatar)\b", q, re.I):
            logs = _lire_logs_recents(10)
            if logs:
                extra += "\n\nLogs Jarvis :\n" + logs
        gen_cfg = {"temperature": 0.3, "maxOutputTokens": 450}
        contents = list(_HISTORIQUE[-6:]) + [{"role": "user", "parts": [{"text": q + extra}]}]
    hote = "generativelanguage." + "google" + "apis.com"
    url = f"https://{hote}/v1beta/models/gemini-3.5-flash-lite:generateContent"
    payload = {"systemInstruction": {"parts": [{"text": sys_txt}]}, "contents": contents, "generationConfig": gen_cfg}
    try:
        data = None
        for t_i in range(3):
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json", "x-goog-api-key": cle}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=14) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    break
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 503) and t_i < 2:
                    time.sleep(1.5)
                    continue
                raise
        parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        brut = "\n".join(p.get("text", "") for p in parts).strip()
        brut = re.sub(r"[^.!?\n]*\b(?:IA|I\.A\.)\s+de\s+renfort\b[^.!?\n]*[.!?]?\s*", "", brut, flags=re.I).strip() or brut   # jamais « l'IA de renfort » a voix haute
        if est_cmd:
            obj = json.loads(brut)
            exp = str(obj.get("explication") or "J'ai préparé la commande.").strip()
            cmd_ps = str(obj.get("commande_ps") or "").strip()
            if nettoyer_fn:
                exp = nettoyer_fn(exp)
            _HISTORIQUE.clear()
            if not cmd_ps or re.search(r"discussion_fluide|gemini_api|Assistant-PC\\scripts", cmd_ps, re.I):
                parler_fn("Par sécurité, je ne modifie pas mes propres scripts, Virus.")
                return
            try:
                subprocess.run(["clip"], input=cmd_ps.encode("utf-16le"), check=False)
            except Exception:
                pass
            if isinstance(a_confirmer, dict):
                a_confirmer["action"] = lambda c=cmd_ps: _executer_ps_valide(c, parler_fn, log_fn)
                a_confirmer["refus"] = None
                a_confirmer["expire"] = time.time() + 75.0
                parler_fn(exp + " Tu veux que je la lance, Virus ?")
            else:
                parler_fn(exp + " Je l'ai copiée dans ton presse-papiers, Virus.")
            return
        texte = nettoyer_fn(brut) if nettoyer_fn else brut
        texte = re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", texte)).strip()
        if len(texte) > 750:
            c = texte[:750]
            dp = max(c.rfind("."), c.rfind("!"), c.rfind("?"))
            texte = c[:dp + 1] if dp > 150 else c + "."
        if not texte:
            parler_fn("Gemini n'a rien renvoyé, Virus.")
            return
        _HISTORIQUE.extend([{"role": "user", "parts": [{"text": q}]}, {"role": "model", "parts": [{"text": texte}]}])
        _HISTORIQUE = _HISTORIQUE[-6:]
        parler_fn(texte)
    except urllib.error.HTTPError as e:
        parler_fn("Erreur serveur Gemini %s, Virus." % e.code)
    except Exception as e:
        if log_fn:
            log_fn("API Gemini erreur :", str(e))
        parler_fn("Je n'arrive pas à joindre Gemini pour l'instant, Virus.")