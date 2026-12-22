# -*- coding: utf-8 -*-
"""Dossiers partagés entre les PC de la famille (bibliothèque standard seulement).

Sur le Bureau, un dossier « Partage <personne> » par personne :
  - ce qu'on glisse dedans est envoyé à cette personne, puis rangé dans « Envoyés » (jamais effacé) ;
  - ce que la personne envoie arrive dans « Reçus ».
Chaque PC a sa propre clé (créée toute seule, jamais affichée) ; le premier PC (celui de Virus)
valide les autres. Si quoi que ce soit échoue, Jarvis continue normalement."""
import os, json, time, hashlib, secrets, threading, subprocess, urllib.request, urllib.error

URL = os.environ.get("JARVIS_PARTAGE_URL", "https://jarvis-partage.depanne-services.workers.dev")
DOSSIER_CFG = os.environ.get("JARVIS_PARTAGE_DIR") or os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "JarvisPartage")
BUREAU = os.environ.get("JARVIS_PARTAGE_BUREAU") or os.path.join(
    os.environ.get("USERPROFILE", os.path.expanduser("~")), "Desktop")
MAX_FIC = 25 * 1024 * 1024
SOUS_RECUS, SOUS_ENVOYES, SOUS_GROS = "Reçus", "Envoyés", "Trop gros (max 25 Mo)"
NOM_OK = lambda s: bool(s) and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in s) and len(s) <= 20


def _fichier_cfg():
    return os.path.join(DOSSIER_CFG, "partage.json")


def _fichier_cle():
    return os.path.join(DOSSIER_CFG, "cle.txt")


def lire_config(moi_defaut=None):
    """Configuration de ce PC. Sans fichier ET sans nom par défaut : le module reste endormi."""
    try:
        with open(_fichier_cfg(), "r", encoding="utf-8") as f:
            c = json.load(f)
        if NOM_OK(c.get("moi", "")) and isinstance(c.get("contacts"), list):
            return c
    except Exception:
        pass
    c = config_pour(moi_defaut) if moi_defaut else None
    if c:
        os.makedirs(DOSSIER_CFG, exist_ok=True)
        with open(_fichier_cfg(), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
        return c
    return None


def _sans_accent(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(t)) if unicodedata.category(c) != "Mn").strip().lower()


def qui_suis_je(dossier_install):
    """Reconnaît ce PC d'après les réglages de l'assistant. Inconnu -> None (le module reste endormi)."""
    try:
        with open(os.path.join(dossier_install, "reglages_assistant.json"), "r", encoding="utf-8-sig") as f:
            r = json.load(f)
    except Exception:
        return None
    nom, util = _sans_accent(r.get("nom_assistant", "")), _sans_accent(r.get("nom_utilisateur", ""))
    if nom == "jarvis" and util == "virus":
        return "virus"
    if nom == "leo":
        return "pere"
    if nom == "lea":
        return "femme"
    return None


def config_pour(moi):
    if moi == "virus":
        return {"moi": "virus", "intervalle": 20,
                "contacts": [{"qui": "femme", "dossier": "Partage ma femme"},
                             {"qui": "pere", "dossier": "Partage mon père"}]}
    if moi in ("pere", "femme"):
        return {"moi": moi, "intervalle": 120, "contacts": [{"qui": "virus", "dossier": "Partage Virus"}]}
    return None


def lire_cle():
    """Clé de ce PC : créée une seule fois, 64 caractères hexadécimaux, gardée dans son dossier de configuration."""
    try:
        with open(_fichier_cle(), "r", encoding="utf-8") as f:
            v = f.read().strip().lower()
        if len(v) == 64 and all(c in "0123456789abcdef" for c in v):
            return v
    except Exception:
        pass
    os.makedirs(DOSSIER_CFG, exist_ok=True)
    v = secrets.token_hex(32)
    tmp = _fichier_cle() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(v)
    os.replace(tmp, _fichier_cle())
    return v


class Client:
    def __init__(self, moi, cle):
        self.moi, self.cle = moi, cle

    def appel(self, methode, chemin, corps=None, octets=None, delai=30):
        data = octets if octets is not None else (json.dumps(corps).encode("utf-8") if corps is not None else None)
        ct = "application/octet-stream" if octets is not None else "application/json"
        req = urllib.request.Request(URL + chemin, data=data, method=methode, headers={
            "content-type": ct, "user-agent": "JarvisPartage/1.0", "X-Cle": self.cle, "X-Qui": self.moi})
        try:
            with urllib.request.urlopen(req, timeout=delai) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            try:
                return e.code, e.read()
            except Exception:
                return e.code, b""
        except Exception:
            return 0, b""

    def json(self, methode, chemin, corps=None):
        code, brut = self.appel(methode, chemin, corps=corps)
        try:
            return code, json.loads(brut.decode("utf-8") or "{}")
        except Exception:
            return code, {}


def nom_libre(dossier, nom):
    base, ext = os.path.splitext(nom)
    p, i = os.path.join(dossier, nom), 1
    while os.path.exists(p):
        i += 1
        p = os.path.join(dossier, "%s (%d)%s" % (base, i, ext))
    return p


def nom_sur(nom):
    nom = os.path.basename(str(nom)).strip().strip(".")
    for c in '\\/:*?"<>|':
        nom = nom.replace(c, "_")
    return nom[:120] or "fichier"


def prevenir_windows(texte):
    """Petite bulle près de l'horloge. Texte passé par variable d'environnement (pas de code injecté)."""
    try:
        script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                  "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
                  "$n.Visible=$true;$n.ShowBalloonTip(8000,'Jarvis',$env:JARVIS_TXT,'Info');Start-Sleep -Seconds 9;$n.Dispose()")
        env = dict(os.environ, JARVIS_TXT=texte)
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script], env=env,
                         creationflags=0x08000000)
    except Exception:
        pass


class Partage:
    def __init__(self, cfg, log=print, prevenir=None):
        self.cfg, self.log = cfg, log
        self.prevenir = prevenir or (prevenir_windows if os.name == "nt" else (lambda t: None))
        self.cl = Client(cfg["moi"], lire_cle())
        self.jumele = False
        self.annonce_attente = False
        self.pas_avant_jumelage = 0.0   # apres une cle refusee : pause longue
        self.vus = {}        # chemin -> (taille, mtime) vus au tour précédent (fichier stable avant envoi)
        self.pas_avant = {}  # chemin -> heure avant laquelle on n'essaie plus (échec d'envoi)
        self.dossiers = {}
        for c in cfg["contacts"]:
            if NOM_OK(c.get("qui", "")) and c.get("dossier"):
                racine = os.path.join(BUREAU, c["dossier"])
                self.dossiers[c["qui"]] = racine
                for sous in ("", SOUS_RECUS, SOUS_ENVOYES):
                    os.makedirs(os.path.join(racine, sous) if sous else racine, exist_ok=True)

    # ---- jumelage ----
    def jumeler(self):
        if time.time() < self.pas_avant_jumelage:
            return False
        code, r = self.cl.json("GET", "/v1/jumeler")
        if code == 200 and r.get("ok"):
            if not self.jumele:
                self.log("Partage : jumelé avec le relais (%s)." % self.cl.moi)
            self.jumele, self.annonce_attente = True, False
            return True
        if code == 403 and not self.annonce_attente:
            self.log("Partage : ce PC attend d'être validé par Virus (jumelage non ouvert).")
            self.annonce_attente = True
        elif code == 401:
            self.log("Partage : clé refusée par le relais (nouvel essai dans 15 minutes).")
            self.pas_avant_jumelage = time.time() + 900
        return False

    # ---- réception ----
    def recevoir(self, f):
        de = f.get("de", "")
        racine = self.dossiers.get(de)
        if not racine:
            return  # expéditeur sans dossier chez nous : on ne touche à rien
        nom, taille, n, fid = nom_sur(f.get("nom")), int(f.get("taille", 0)), int(f.get("n", 0)), int(f["id"])
        final = nom_libre(os.path.join(racine, SOUS_RECUS), nom)
        tmp = final + ".part"
        try:
            total = 0
            with open(tmp, "wb") as out:
                for k in range(n):
                    code, brut = self.cl.appel("GET", "/v1/lire?id=%d&n=%d" % (fid, k))
                    if code != 200 or not brut:
                        raise IOError("morceau %d, code %s" % (k, code))
                    out.write(brut)
                    total += len(brut)
            if total != taille:
                raise IOError("taille %d au lieu de %d" % (total, taille))
            os.replace(tmp, final)
        except Exception as e:
            try:
                os.remove(tmp)
            except Exception:
                pass
            self.log("Partage : fichier non reçu (%s) : %s" % (nom, e))
            return
        self.cl.json("POST", "/v1/supprimer?id=%d" % fid)
        self.log("Partage : fichier reçu de %s : %s" % (de, os.path.basename(final)))
        self.prevenir("Nouveau fichier reçu dans « %s » : %s" % (os.path.basename(racine), os.path.basename(final)))

    # ---- envoi ----
    def envoyer(self, quoi, chemin):
        racine = self.dossiers[quoi]
        nom, taille = nom_sur(os.path.basename(chemin)), os.path.getsize(chemin)
        if taille <= 0:
            return
        if taille > MAX_FIC:
            os.makedirs(os.path.join(racine, SOUS_GROS), exist_ok=True)
            os.replace(chemin, nom_libre(os.path.join(racine, SOUS_GROS), nom))
            self.log("Partage : fichier trop gros (max 25 Mo) :", nom)
            self.prevenir("« %s » dépasse 25 Mo : il n'a pas été envoyé." % nom)
            return
        code, r = self.cl.json("POST", "/v1/debut", {"nom": nom, "taille": taille, "pour": quoi})
        if code != 200 or not r.get("ok"):
            self.log("Partage : envoi refusé (%s) code %s %s" % (nom, code, r.get("raison", "")))
            self.pas_avant[chemin] = time.time() + 60
            return
        fid, morceau, n = r["id"], r["morceau"], r["n"]
        with open(chemin, "rb") as f:
            for k in range(n):
                part = f.read(morceau)
                for essai in range(3):
                    c2, _ = self.cl.appel("PUT", "/v1/morceau?id=%d&n=%d" % (fid, k), octets=part)
                    if c2 == 200:
                        break
                    time.sleep(1 + essai)
                else:
                    self.log("Partage : envoi interrompu (%s), morceau %d" % (nom, k))
                    self.pas_avant[chemin] = time.time() + 60
                    return
        c3, _ = self.cl.json("POST", "/v1/fin?id=%d" % fid)
        if c3 != 200:
            self.log("Partage : envoi non terminé (%s) code %s" % (nom, c3))
            self.pas_avant[chemin] = time.time() + 60
            return
        os.replace(chemin, nom_libre(os.path.join(racine, SOUS_ENVOYES), nom))
        self.log("Partage : fichier envoyé à %s : %s" % (quoi, nom))

    def surveiller_dossiers(self):
        maintenant = time.time()
        for quoi, racine in self.dossiers.items():
            try:
                noms = os.listdir(racine)
            except Exception:
                continue
            for nom in noms:
                p = os.path.join(racine, nom)
                if not os.path.isfile(p) or nom.lower().endswith((".part", ".tmp", ".crdownload")) or nom.startswith("~$"):
                    continue
                if self.pas_avant.get(p, 0) > maintenant:
                    continue
                try:
                    st = os.stat(p)
                except Exception:
                    continue
                cle = (st.st_size, int(st.st_mtime))
                if self.vus.get(p) != cle or maintenant - st.st_mtime < 2:
                    self.vus[p] = cle   # encore en train d'être copié : on attend le prochain tour
                    continue
                self.vus.pop(p, None)
                if not self.jumele and not self.jumeler():
                    return
                self.envoyer(quoi, p)

    def verifier_boite(self):
        if not self.jumele and not self.jumeler():
            return
        code, r = self.cl.json("GET", "/v1/boite")
        if code == 401:
            self.jumele = False
            return
        if code == 200 and r.get("ok"):
            for f in r.get("fichiers", []):
                self.recevoir(f)

    def boucle(self):
        intervalle = max(10, int(self.cfg.get("intervalle", 120)))
        self.log("Partage : démarré (%s), vérification toutes les %d s." % (self.cl.moi, intervalle))
        prochain = 0.0
        while True:
            try:
                self.surveiller_dossiers()
                if time.time() >= prochain:
                    self.verifier_boite()
                    prochain = time.time() + (intervalle if self.jumele else max(intervalle, 60))
            except Exception as e:
                self.log("Partage : erreur ignorée :", e)
            time.sleep(3)


def demarrer(moi_defaut=None, log=print, prevenir=None):
    """À appeler une fois par Jarvis. Ne bloque pas, ne lève jamais d'erreur."""
    try:
        cfg = lire_config(moi_defaut)
        if not cfg:
            return None
        p = Partage(cfg, log=log, prevenir=prevenir)
        t = threading.Thread(target=p.boucle, name="partage-fichiers", daemon=True)
        t.start()
        return t
    except Exception as e:
        try:
            log("Partage : non démarré :", e)
        except Exception:
            pass
        return None


def demarrer_auto(dossier_install, log=print, prevenir=None):
    """Version pour le vrai Jarvis (et les PC de la famille) : le PC se reconnaît tout seul."""
    try:
        moi = qui_suis_je(dossier_install)
        if not moi:
            return None
        return demarrer(moi, log=log, prevenir=prevenir)
    except Exception as e:
        try:
            log("Partage : non démarré :", e)
        except Exception:
            pass
        return None


def _cli(argv):
    """Pour Virus seulement : python partage_fichiers.py --autoriser femme   (ouvre 15 minutes pour un nouveau PC)
                              python partage_fichiers.py --retirer femme"""
    cfg = lire_config("virus")
    cl = Client(cfg["moi"], lire_cle())
    if len(argv) == 2 and argv[0] in ("--autoriser", "--retirer") and NOM_OK(argv[1]):
        cl.json("GET", "/v1/jumeler")
        chemin = "/v1/ouvrir?pour=" if argv[0] == "--autoriser" else "/v1/retirer?pour="
        code, r = cl.json("POST", chemin + argv[1])
        print("OK" if code == 200 and r.get("ok") else "Refusé (code %s, %s)" % (code, r.get("raison", "")))
        return 0 if code == 200 else 1
    print("Usage : --autoriser <nom> | --retirer <nom>")
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(_cli(sys.argv[1:]))
