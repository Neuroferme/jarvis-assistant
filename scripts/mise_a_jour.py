# -*- coding: utf-8 -*-
"""Mise a jour automatique de l'assistant.

Au lancement : regarde le depot en ligne, telecharge ce qui a change, garde une copie de l'ancien fichier,
et ne touche JAMAIS aux reglages, a la memoire, aux journaux ni aux connexions de la personne.
Si Internet ne marche pas ou si quelque chose cloche, il ne fait rien et l'assistant demarre comme avant.

Utilisation :
  python mise_a_jour.py                 mise a jour (a lancer avant l'assistant)
  python mise_a_jour.py --verifier      dit seulement ce qui changerait, ne modifie rien
  python mise_a_jour.py --raccorder     branche un assistant deja installe (ajoute la mise a jour a son lanceur), puis met a jour
  python mise_a_jour.py --silencieux    comme la mise a jour, avec un seul message court
"""
import ast, hashlib, json, os, re, shutil, subprocess, sys, time, urllib.parse, urllib.request

DEPOT = os.environ.get("JARVIS_MAJ_URL") or "https://raw.githubusercontent.com/Neuroferme/jarvis-assistant/main"
ICI = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.environ.get("JARVIS_INSTALL") or os.path.dirname(ICI)
ETAT = os.path.join(INSTALL, "maj_etat.json")
LOG = os.path.join(INSTALL, "maj_log.txt")
CONFIG = os.path.join(INSTALL, "maj_config.json")        # facultatif : {"avatar": "...", "sauvegarde": "..."}

# jamais ecrases, meme si un jour ils se retrouvaient dans le depot
PROTEGES = {"reglages_assistant.json", "memoire_jarvis.json", "registre_erreurs.json", "profil_materiel.json",
            "maj_config.json", "maj_etat.json", "maj_modules.json", "jarvis_log.txt", "etat_jarvis.txt"}
CRLF = (".bat", ".cmd", ".vbs", ".ps1")


def log(*a):
    ligne = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    except Exception:
        pass
    return ligne


def lire_json(chemin, defaut):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defaut


def telecharger(url, delai=10):
    req = urllib.request.Request(url, headers={"User-Agent": "assistant-maj"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return r.read()


def _bureau():
    maison = os.path.expanduser("~")
    bureau = os.path.join(maison, "Desktop")
    if os.name == "nt":
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                               capture_output=True, text=True, timeout=15)
            if r.stdout.strip() and os.path.isdir(r.stdout.strip()):
                bureau = r.stdout.strip()
        except Exception:
            pass
    return bureau


def reperes():
    """Ce que chaque {{REPERE}} vaut sur CE PC."""
    cfg = lire_json(CONFIG, {})
    py = sys.executable
    if os.path.basename(py).lower() == "pythonw.exe":
        py = os.path.join(os.path.dirname(py), "python.exe")
    return {"PYTHON": py, "INSTALL": INSTALL,
            "AVATAR": cfg.get("avatar") or os.path.join(INSTALL, "Avatar"),
            "BACKUP": cfg.get("sauvegarde") or os.path.join(INSTALL, "Sauvegarde"),
            "DESKTOP": _bureau(),
            "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Local")),
            "HOME": os.path.expanduser("~")}


def appliquer_reperes(texte, valeurs):
    for nom, val in valeurs.items():
        texte = texte.replace("{{%s2}}" % nom, val.replace("\\", "\\\\"))     # dans une chaine Python ordinaire
        texte = texte.replace("{{%s}}" % nom, val)
    return texte


def chemin_local(rel, valeurs):
    morceaux = rel.split("/")
    if morceaux[0] == "avatar":
        return os.path.join(valeurs["AVATAR"], *morceaux[1:])
    return os.path.join(INSTALL, *morceaux)


def rel_sain(rel):
    morceaux = rel.split("/")
    return not (rel.startswith("/") or ":" in rel or ".." in morceaux or "" in morceaux or morceaux[-1] in PROTEGES)


def a_mettre_a_jour(manifest, etat, valeurs):
    liste = []
    for rel, sha in sorted(manifest.get("fichiers", {}).items()):
        if not rel_sain(rel):
            continue
        if etat.get(rel) == sha and os.path.exists(chemin_local(rel, valeurs)):
            continue
        liste.append(rel)
    return liste


def mettre_a_jour(rel, sha, valeurs, dossier_copie):
    """True si le fichier est a jour a la fin. Ne remplace jamais un fichier par quelque chose de douteux."""
    brut = telecharger(DEPOT + "/" + urllib.parse.quote(rel))
    if hashlib.sha256(brut.replace(b"\r\n", b"\n")).hexdigest() != sha:
        log("ERREUR contenu inattendu, fichier ignore :", rel)
        return False
    texte = appliquer_reperes(brut.decode("utf-8"), valeurs).replace("\r\n", "\n")
    if rel.endswith(".py"):
        try:
            ast.parse(texte.lstrip("\ufeff"))      # le BOM du debut est normal, Python le lit sans souci
        except SyntaxError as e:
            log("ERREUR le fichier ne se lit pas, ignore :", rel, e)
            return False
    if rel.endswith(CRLF):
        texte = texte.replace("\n", "\r\n")
    nouveau = texte.encode("utf-8")
    dest = chemin_local(rel, valeurs)
    if os.path.isfile(dest):
        with open(dest, "rb") as f:
            if f.read() == nouveau:
                return True
        copie = os.path.join(dossier_copie, *rel.split("/"))
        os.makedirs(os.path.dirname(copie), exist_ok=True)
        shutil.copy2(dest, copie)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".maj_tmp"
    with open(tmp, "wb") as f:
        f.write(nouveau)
    os.replace(tmp, dest)
    return True


def principal(verifier=False, silencieux=False):
    try:
        manifest = json.loads(telecharger(DEPOT + "/manifest.json").decode("utf-8"))
    except Exception as e:
        log("Pas de verification (Internet ou depot injoignable) :", e)
        return 0
    valeurs = reperes()
    etat = lire_json(ETAT, {}).get("fichiers", {})
    liste = a_mettre_a_jour(manifest, etat, valeurs)
    if verifier:
        print("%d fichier(s) a mettre a jour." % len(liste))
        for rel in liste:
            print("  -", rel)
        return len(liste)
    if not liste:
        log("Deja a jour (version %s)." % manifest.get("version"))
        return 0
    sauvegarde = valeurs["BACKUP"] if os.path.isdir(os.path.dirname(valeurs["BACKUP"])) else INSTALL
    dossier_copie = os.path.join(sauvegarde, "maj_" + time.strftime("%Y%m%d_%H%M%S"))
    bons = 0
    for rel in liste:
        try:
            if mettre_a_jour(rel, manifest["fichiers"][rel], valeurs, dossier_copie):
                etat[rel] = manifest["fichiers"][rel]
                bons += 1
        except Exception as e:
            log("ERREUR", rel, e)
    try:
        with open(ETAT, "w", encoding="utf-8") as f:
            json.dump({"version": manifest.get("version"), "fichiers": etat}, f, indent=1, sort_keys=True)
    except Exception as e:
        log("ERREUR enregistrement de l'etat :", e)
    m = log("Mise a jour : %d fichier(s) sur %d, version %s. Anciennes copies : %s" % (bons, len(liste), manifest.get("version"), dossier_copie))
    print(("Assistant mis a jour (%d fichier(s))." % bons) if silencieux else m)
    return bons


def brancher_lanceurs():
    """Ajoute la mise a jour au lanceur Lancer_*.bat deja present (une seule fois, avec copie de l'ancien)."""
    maj = os.path.join(INSTALL, "scripts", "mise_a_jour.py")
    fait = 0
    for nom in sorted(os.listdir(INSTALL)):
        if not (nom.lower().startswith("lancer_") and nom.lower().endswith(".bat")):
            continue
        chemin = os.path.join(INSTALL, nom)
        with open(chemin, "rb") as f:
            brut = f.read()
        texte = brut.decode("utf-8", "replace")
        if "mise_a_jour.py" in texte:
            continue
        lignes = texte.replace("\r\n", "\n").split("\n")
        for i, l in enumerate(lignes):
            m = re.match(r'^\s*"(.+?python(?:w)?\.exe)"\s+discussion_fluide\.py', l, re.I)
            if m:
                py = m.group(1)
                lignes.insert(i, 'REM mise a jour automatique avant le demarrage')
                lignes.insert(i + 1, '"%s" "%s" --silencieux' % (py, maj))
                shutil.copy2(chemin, chemin + ".bak_maj")
                with open(chemin, "wb") as f:
                    f.write("\r\n".join(lignes).encode("utf-8"))
                log("Lanceur branche :", nom)
                fait += 1
                break
    return fait


def demander_ville():
    """Une seule fois : si les reglages n'ont pas de ville, la demande et l'ecrit (pour la meteo). Jamais bloquant."""
    chemin = os.path.join(INSTALL, "reglages_assistant.json")
    if not os.path.isfile(chemin):
        return False
    try:
        with open(chemin, encoding="utf-8-sig") as f:
            reg = json.load(f)
        v = reg.get("ville") or {}
        if v.get("nom") and v.get("lat") is not None and v.get("lon") is not None:
            return False
    except Exception as e:
        log("Ville : reglages illisibles, rien ecrit :", e)
        return False
    try:
        for _ in range(3):
            nom = input("\n  Quelle est votre ville (pour la meteo) ? Entree pour passer : ").strip()
            if not nom:
                return False
            url = "https://geocoding-api.open-meteo.com/v1/search?count=5&language=fr&name=" + urllib.parse.quote(nom)
            res = json.loads(telecharger(url, 10).decode("utf-8")).get("results") or []
            res = [r for r in res if r.get("country_code") == "FR"] or res
            if not res:
                print("  Ville introuvable, essayez encore.")
                continue
            r = res[0]
            reg["ville"] = {"nom": r["name"], "lat": round(float(r["latitude"]), 3), "lon": round(float(r["longitude"]), 3)}
            shutil.copy2(chemin, chemin + ".bak_ville")
            tmp = chemin + ".maj_tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(reg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, chemin)
            print("  Ville enregistree : %s%s" % (r["name"], (" (" + r["admin2"] + ")") if r.get("admin2") else ""))
            log("Ville enregistree :", r["name"])
            return True
    except (EOFError, KeyboardInterrupt):
        return False
    except Exception as e:
        log("Ville : non enregistree :", e)
        print("  Pas de connexion pour la ville : elle pourra etre ajoutee plus tard.")
    return False


def _icone(chemin, couleur_hex):
    """Dessine l'icone (anneaux + onde quantique, comme l'avatar) avec la couleur de l'assistant. Faux si PIL manque."""
    try:
        import colorsys, math
        from PIL import Image, ImageDraw, ImageFilter
        h = couleur_hex if re.fullmatch(r"#[0-9a-fA-F]{6}", couleur_hex or "") else "#00e5ff"
        r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
        hh, ss, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        r2, g2, b2 = colorsys.hsv_to_rgb((hh - 0.07) % 1.0, min(1.0, ss * 1.05), vv)
        c1, c2 = (r, g, b), (int(r2 * 255), int(g2 * 255), int(b2 * 255))
        T = 512
        cx = cy = T // 2
        net = Image.new("RGB", (T, T), (0, 0, 0))
        d = ImageDraw.Draw(net)
        for k in range(6):
            r0 = 70 + k * 28
            a = 0.07 * (1 + 0.15 * k)
            ph = 0.7 * (k + 1) * (1 if k % 2 == 0 else -1)
            pts = []
            for i in range(181):
                th = 2 * math.pi * i / 180
                rr = r0 * (1 + a * (math.sin(3 * th + ph) + 0.6 * math.sin(5 * th - 1.7 * ph) + 0.35 * math.sin(8 * th + 0.9 * ph)))
                pts.append((cx + rr * math.cos(th), cy + rr * math.sin(th)))
            cl = 1.0 - k * 0.11
            col = tuple(int(c * cl) for c in (c1 if k % 2 == 0 else c2))
            d.line(pts, fill=col, width=6, joint="curve")
        pts = []
        for x in range(0, T + 1, 4):
            f = math.sin(math.pi * x / T) ** 1.4
            y = cy + f * 70 * (0.55 * math.sin(x * 0.034 + 1.2) + 0.3 * math.sin(x * 0.07 - 2.0) + 0.4 * math.sin(x * 0.016 + 0.5))
            pts.append((x, y))
        d.line(pts, fill=(255, 255, 235), width=5, joint="curve")
        d.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=(255, 255, 255))
        d.ellipse((cx - 30, cy - 30, cx + 30, cy + 30), outline=c1, width=5)
        glow = net.filter(ImageFilter.GaussianBlur(10))
        fond = Image.new("RGB", (T, T), (5, 11, 20))
        from PIL import ImageChops
        img = ImageChops.add(ImageChops.add(fond, glow), net)
        img = img.resize((256, 256), Image.LANCZOS)
        img.save(chemin, format="ICO", sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
        return True
    except Exception as e:
        log("Icone non creee :", e)
        return False


def creer_raccourci():
    """Raccourci sur le bureau (nom de l'assistant, icone onde quantique). Une seule fois : ne remplace jamais un raccourci existant."""
    if os.name != "nt":
        return False
    lanceurs = sorted(n for n in os.listdir(INSTALL) if n.lower().startswith("lancer_") and n.lower().endswith(".bat"))
    if not lanceurs:
        return False
    reg = lire_json(os.path.join(INSTALL, "reglages_assistant.json"), {})
    nom = re.sub(r'[<>:"/\\|?*]', "", str(reg.get("nom_assistant") or "Assistant")).strip() or "Assistant"
    bureau = _bureau()
    lien = os.path.join(bureau, nom + ".lnk")
    if os.path.exists(lien):
        return False
    ico = os.path.join(INSTALL, "assistant.ico")
    if not os.path.isfile(ico):
        _icone(ico, str(reg.get("couleur_avatar") or ""))
    env = dict(os.environ, J_LNK=lien, J_CIBLE=os.path.join(INSTALL, lanceurs[0]), J_DOSSIER=INSTALL,
               J_ICO=(ico + ",0") if os.path.isfile(ico) else "")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
          "$s.TargetPath=$env:J_CIBLE;$s.WorkingDirectory=$env:J_DOSSIER;"
          "if($env:J_ICO){$s.IconLocation=$env:J_ICO};$s.Save()")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True, timeout=30)
    ok = r.returncode == 0 and os.path.exists(lien)
    log("Raccourci bureau :", lien if ok else "echec " + (r.stderr or "")[:200])
    if ok:
        print("  Raccourci cree sur le bureau : %s" % nom)
    return ok


def dossier_demarrage():
    """Dossier Demarrage de Windows de la personne (ce qui s'y trouve se lance a l'ouverture de la session)."""
    d = os.environ.get("JARVIS_DEMARRAGE")
    if d:
        return d
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def demarrage_auto():
    """Fait lancer l'assistant a l'ouverture de Windows : un raccourci vers son lanceur dans le dossier Demarrage.
    Une seule fois : si un raccourci ou un lanceur de l'assistant y est deja, ne touche a rien. Ne plante jamais."""
    try:
        if os.name != "nt" and not os.environ.get("JARVIS_DEMARRAGE"):
            return False
        lanceurs = sorted(n for n in os.listdir(INSTALL) if n.lower().startswith("lancer_") and n.lower().endswith(".bat"))
        if not lanceurs:
            return False
        reg = lire_json(os.path.join(INSTALL, "reglages_assistant.json"), {})
        nom = re.sub(r'[<>:"/\\|?*]', "", str(reg.get("nom_assistant") or "Assistant")).strip() or "Assistant"
        dossier = dossier_demarrage()
        os.makedirs(dossier, exist_ok=True)
        mots = {nom.lower(), "jarvis", "assistant"} | {os.path.splitext(n)[0].lower() for n in lanceurs}
        for existant in os.listdir(dossier):
            bas = existant.lower()
            if any(m in bas for m in mots):
                return False
        lien = os.path.join(dossier, nom + ".lnk")
        ico = os.path.join(INSTALL, "assistant.ico")
        env = dict(os.environ, J_LNK=lien, J_CIBLE=os.path.join(INSTALL, lanceurs[0]), J_DOSSIER=INSTALL,
                   J_ICO=(ico + ",0") if os.path.isfile(ico) else "")
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
              "$s.TargetPath=$env:J_CIBLE;$s.WorkingDirectory=$env:J_DOSSIER;$s.WindowStyle=7;"
              "if($env:J_ICO){$s.IconLocation=$env:J_ICO};$s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True, timeout=30)
        ok = r.returncode == 0 and os.path.exists(lien)
        log("Demarrage automatique :", lien if ok else "echec " + (r.stderr or "")[:200])
        return ok
    except Exception as e:
        log("Demarrage automatique impossible :", repr(e)[:150])
        return False


def raccourci_chat():
    """Raccourci sur le bureau « Ecrire a <nom> » : ouvre la fenetre pour ecrire a l'assistant. Une seule fois."""
    try:
        if os.name != "nt":
            return False
        chat = os.path.join(INSTALL, "scripts", "vip", "vip_chat.py")
        if not os.path.isfile(chat):
            return False
        reg = lire_json(os.path.join(INSTALL, "reglages_assistant.json"), {})
        nom = re.sub(r'[<>:"/\\|?*]', "", str(reg.get("nom_assistant") or "Assistant")).strip() or "Assistant"
        lien = os.path.join(_bureau(), "Ecrire a " + nom + ".lnk")
        if os.path.exists(lien):
            return False
        py = sys.executable or "python"
        pw = os.path.join(os.path.dirname(py), "pythonw.exe")
        ico = os.path.join(INSTALL, "assistant.ico")
        env = dict(os.environ, J_LNK=lien, J_CIBLE=pw if os.path.isfile(pw) else py, J_ARGS='"%s"' % chat, J_DOSSIER=INSTALL,
                   J_ICO=(ico + ",0") if os.path.isfile(ico) else "")
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
              "$s.TargetPath=$env:J_CIBLE;$s.Arguments=$env:J_ARGS;$s.WorkingDirectory=$env:J_DOSSIER;"
              "if($env:J_ICO){$s.IconLocation=$env:J_ICO};$s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True, timeout=30)
        ok = r.returncode == 0 and os.path.exists(lien)
        log("Raccourci chat :", lien if ok else "echec " + (r.stderr or "")[:200])
        return ok
    except Exception as e:
        log("Raccourci chat impossible :", repr(e)[:150])
        return False


def raccourci_licence():
    """Raccourci sur le bureau « Entrer un code VIP » : rouvre la fenetre pour taper un code VIP plus tard. Une seule fois."""
    try:
        if os.name != "nt":
            return False
        script = os.path.join(INSTALL, "scripts", "vip", "vip_licence.py")
        if not os.path.isfile(script):
            return False
        lien = os.path.join(_bureau(), "Entrer un code VIP.lnk")
        if os.path.exists(lien):
            return False
        py = sys.executable or "python"
        pw = os.path.join(os.path.dirname(py), "pythonw.exe")
        ico = os.path.join(INSTALL, "assistant.ico")
        env = dict(os.environ, J_LNK=lien, J_CIBLE=pw if os.path.isfile(pw) else py, J_ARGS='"%s"' % script, J_DOSSIER=INSTALL,
                   J_ICO=(ico + ",0") if os.path.isfile(ico) else "")
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
              "$s.TargetPath=$env:J_CIBLE;$s.Arguments=$env:J_ARGS;$s.WorkingDirectory=$env:J_DOSSIER;"
              "if($env:J_ICO){$s.IconLocation=$env:J_ICO};$s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True, timeout=30)
        ok = r.returncode == 0 and os.path.exists(lien)
        log("Raccourci code VIP :", lien if ok else "echec " + (r.stderr or "")[:200])
        return ok
    except Exception as e:
        log("Raccourci code VIP impossible :", repr(e)[:150])
        return False



def raccourci_cle_gemini():
    """Raccourci sur le bureau « Cle Gemini » : ouvre la fenetre pour coller sa cle Gemini. Une seule fois."""
    try:
        if os.name != "nt":
            return False
        script = os.path.join(INSTALL, "scripts", "gemini_fenetre.py")
        if not os.path.isfile(script):
            return False
        lien = os.path.join(_bureau(), "Cle Gemini.lnk")
        if os.path.exists(lien):
            return False
        py = sys.executable or "python"
        pw = os.path.join(os.path.dirname(py), "pythonw.exe")
        ico = os.path.join(INSTALL, "assistant.ico")
        env = dict(os.environ, J_LNK=lien, J_CIBLE=pw if os.path.isfile(pw) else py, J_ARGS='"%s"' % script, J_DOSSIER=INSTALL,
                   J_ICO=(ico + ",0") if os.path.isfile(ico) else "")
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
              "$s.TargetPath=$env:J_CIBLE;$s.Arguments=$env:J_ARGS;$s.WorkingDirectory=$env:J_DOSSIER;"
              "if($env:J_ICO){$s.IconLocation=$env:J_ICO};$s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True, timeout=30)
        ok = r.returncode == 0 and os.path.exists(lien)
        log("Raccourci cle Gemini :", lien if ok else "echec " + (r.stderr or "")[:200])
        return ok
    except Exception as e:
        log("Raccourci cle Gemini impossible :", repr(e)[:150])
        return False

def _python_console():
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        c = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(c):
            return c
    return exe


def modules_manquants():
    """Modules de modules.json absents de CE Python."""
    import importlib.util
    res = []
    for m in lire_json(os.path.join(INSTALL, "modules.json"), {}).get("modules", []):
        if m.get("windows") and os.name != "nt":
            continue
        try:
            present = importlib.util.find_spec(m["import"]) is not None
        except Exception:
            present = False
        if not present:
            res.append(m)
    return res


def installer_modules(verifier=False):
    """Installe seul ce qui manque. Un echec n'est pas retente avant 24 h ; rien ne bloque jamais le demarrage."""
    try:
        manquants = modules_manquants()
        if verifier:
            print("%d module(s) manquant(s)." % len(manquants))
            for m in manquants:
                print("  -", m["pip"][0])
            return len(manquants)
        if not manquants:
            return 0
        chemin = os.path.join(INSTALL, "maj_modules.json")
        etat = lire_json(chemin, {})
        fait = 0
        for m in manquants:
            cle = m["import"]
            if time.time() - float(etat.get(cle, 0)) < 86400:
                continue
            print("  Installation du module %s (une seule fois, patientez)..." % m["pip"][0])
            try:
                r = subprocess.run([_python_console(), "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary"] + m["pip"],
                                   capture_output=True, text=True, timeout=1800)
                ok, err = r.returncode == 0, (r.stderr or r.stdout or "")[-300:]
            except Exception as e:
                ok, err = False, str(e)
            if ok:
                etat.pop(cle, None)
                fait += 1
                log("Module installe :", m["pip"][0])
            else:
                etat[cle] = time.time()
                log("Module NON installe :", m["pip"][0], err)
                print("  Impossible d'installer %s pour le moment." % m["pip"][0])
        try:
            with open(chemin, "w", encoding="utf-8") as f:
                json.dump(etat, f, indent=1)
        except Exception:
            pass
        if fait:
            print("  %d module(s) installe(s)." % fait)
        return fait
    except Exception as e:
        log("Modules : erreur inattendue :", e)
        return 0


def python_du_lanceur():
    """Le Python utilise par le lanceur Lancer_*.bat (c'est celui qui doit avoir les modules)."""
    try:
        for nom in sorted(os.listdir(INSTALL)):
            if nom.lower().startswith("lancer_") and nom.lower().endswith(".bat"):
                with open(os.path.join(INSTALL, nom), encoding="utf-8", errors="replace") as f:
                    for l in f:
                        m = re.match(r'^\s*"(.+?python(?:w)?\.exe)"\s+(?:"[^"]*mise_a_jour\.py"|discussion_fluide\.py)', l, re.I)
                        if m:
                            return m.group(1)
    except Exception:
        pass
    return None


def modules_pour_le_lanceur():
    py = python_du_lanceur()
    if py and os.path.isfile(py) and os.path.normcase(py) != os.path.normcase(sys.executable):
        subprocess.run([py, os.path.abspath(__file__), "--modules"], timeout=7200)
    else:
        installer_modules()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        if "--raccorder" in args:
            if not os.path.isfile(os.path.join(INSTALL, "scripts", "discussion_fluide.py")):
                print("Dossier de l'assistant introuvable : %s" % INSTALL)
                sys.exit(2)
            n = principal()
            b = brancher_lanceurs()
            demander_ville()
            creer_raccourci()
            demarrage_auto()
            raccourci_chat()
            raccourci_licence()
            raccourci_cle_gemini()
            modules_pour_le_lanceur()
            print("Raccordement termine : %d fichier(s) mis a jour, %d lanceur(s) branche(s)." % (n, b))
        elif "--modules" in args:
            installer_modules(verifier="--verifier" in args)
        elif "--raccourci" in args:
            creer_raccourci()
        elif "--demarrage" in args:
            demarrage_auto()
        else:
            principal(verifier="--verifier" in args, silencieux="--silencieux" in args)
            if "--verifier" not in args:
                demarrage_auto()
                raccourci_chat()
                raccourci_licence()
                raccourci_cle_gemini()
            if "--sans-modules" not in args:
                installer_modules(verifier="--verifier" in args)
    except Exception as e:
        log("ERREUR inattendue :", e)
