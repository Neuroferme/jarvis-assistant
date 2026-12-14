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
            "maj_config.json", "maj_etat.json", "jarvis_log.txt", "etat_jarvis.txt"}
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
            print("Raccordement termine : %d fichier(s) mis a jour, %d lanceur(s) branche(s)." % (n, b))
        else:
            principal(verifier="--verifier" in args, silencieux="--silencieux" in args)
    except Exception as e:
        log("ERREUR inattendue :", e)
