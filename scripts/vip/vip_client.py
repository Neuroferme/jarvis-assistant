# -*- coding: utf-8 -*-
"""Parle au service en ligne Jarvis VIP (bibliothèque standard seulement)."""
import json, os, hashlib, uuid, platform, urllib.request, urllib.error, base64
from vip_codes import empreinte

ICI = os.path.dirname(os.path.abspath(__file__))


def adresse():
    try:
        return json.load(open(os.path.join(ICI, "vip_config.json"), encoding="utf-8"))["service"].rstrip("/")
    except Exception:
        return ""


def numero_pc():
    """Numéro stable et anonyme de ce PC (jamais de nom d'utilisateur ni de fichier)."""
    brut = [str(uuid.getnode()), platform.node(), platform.machine()]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            brut.append(winreg.QueryValueEx(k, "MachineGuid")[0])
    except Exception:
        pass
    return hashlib.sha256(("jarvis-pc|" + "|".join(brut)).encode()).hexdigest()[:16].upper()


def appel(methode, chemin, corps=None, entetes=None, delai=15, url=None):
    base = url or adresse()
    if not base:
        return 0, {"ok": False, "raison": "pas_de_service"}
    data = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(base + chemin, data=data, method=methode, headers={"content-type": "application/json", "user-agent": "JarvisVIP/1.0", **(entetes or {})})  # sans nom de programme, Cloudflare refuse (403) les appels de Python
    try:
        with urllib.request.urlopen(req, timeout=delai) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:
            return e.code, {"ok": False}
    except Exception:
        return 0, {"ok": False, "raison": "hors_ligne"}


def verifier_code(code, url=None):
    """-> (ok, message pour l'écran)"""
    s, j = appel("POST", "/v1/vip/code", {"code_hash": empreinte(code), "pc_id": numero_pc()}, url=url)
    if j.get("ok"):
        return True, ""
    if s == 0:
        return False, "Pas de connexion à internet : impossible de vérifier le code maintenant."
    if j.get("raison") == "bloque":
        if j.get("definitif"):
            return False, "Trop d'essais. Dis au concepteur ce numéro de PC : %s" % numero_pc()
        return False, "Trop d'essais. Réessaie plus tard."
    return False, "Ce code n'est pas bon."


def enregistrer(nom, reponse, vip, code="", url=None):
    """-> (ok, {install_id, token} ou {})"""
    corps = {"nom": nom, "reponse": reponse, "vip": bool(vip), "pc_id": numero_pc()}
    if vip:
        corps["code_hash"] = empreinte(code)
    s, j = appel("POST", "/v1/installation", corps, url=url)
    return bool(j.get("ok")), ({"install_id": j["install_id"], "token": j["token"]} if j.get("ok") else {})


def deposer_sauvegarde(install_id, token, enveloppe, copie_scellee, url=None):
    b64 = lambda b: base64.b64encode(b).decode() if b else None
    s, j = appel("PUT", "/v1/sauvegarde", {"enveloppe": b64(enveloppe), "copie_scellee": b64(copie_scellee)}, {"X-Install": install_id, "X-Token": token}, delai=60, url=url)
    return bool(j.get("ok"))


# ---- côté concepteur ----
def secret_admin():
    try:
        return open(os.path.join(ICI, "vip_admin_secret.txt"), encoding="utf-8").read().strip()
    except Exception:
        return ""


def envoyer_liste(base, url=None):
    """Envoie la liste (personnes + empreintes de codes) puis relit l'état. -> (ok, message)"""
    sec = secret_admin()
    if not sec:
        return False, "Le code secret d'envoi n'est pas créé (lance « Creer_code_secret » une fois)."
    ent = {"X-Admin": sec}
    pers = [{"id": p["id"], "nom": p["nom"], "type": p["type"], "codes": [empreinte(c["code"]) for c in p["pcs"]]} for p in base.personnes]
    s, j = appel("POST", "/admin/sync", {"personnes": pers}, ent, url=url)
    if not j.get("ok"):
        return False, "Envoi impossible (%s)." % ("pas de connexion" if s == 0 else "code secret refusé" if s == 401 else "erreur %s" % s)
    s, l = appel("GET", "/admin/liste", None, ent, url=url)
    if not l.get("ok"):
        return False, "Envoyé, mais impossible de relire l'état."
    verrous = {c["code_hash"]: c for c in l["codes"]}
    for p in base.personnes:
        for c in p["pcs"]:
            v = verrous.get(empreinte(c["code"]))
            if v and v.get("pc_id"):
                c["etat"], c["pc_nom"] = "verrouille", v["pc_id"]
            elif c["etat"] != "bloque":
                c["etat"] = "libre"
    ids = {p["id"] for p in base.personnes}
    ajoutes = 0
    for q in l["personnes"]:  # personnes apparues toutes seules (réponse oui/non d'inconnus ou d'anciens)
        loc = next((p for p in base.personnes if p["nom"].lower() == q["nom"].lower() and p["type"] in ("ancien", "oui", "non")), None)
        if loc and q["type"] in ("oui", "non"):
            loc["type"] = q["type"]
        elif not loc and q["id"] not in ids and q["type"] in ("oui", "non", "vip"):
            base.d["personnes"].append({"id": q["id"], "nom": q["nom"], "type": q["type"], "pcs": []})
            base.d["suivant"] = max(base.d["suivant"], q["id"] + 1)
            ajoutes += 1
    base.sauver()
    return True, "Envoyé. %d nouvelle(s) personne(s) dans la liste." % ajoutes


def debloquer(personne_id, url=None):
    """Débloque UNE personne (ses PC). Il n'existe pas de « tout débloquer »."""
    s, j = appel("POST", "/admin/debloquer", {"personne_id": int(personne_id)}, {"X-Admin": secret_admin()}, url=url)
    return bool(j.get("ok"))


def retrouver_cle_de_secours(personne_id, cle_maitre_privee, url=None):
    """Dépannage (côté concepteur) : -> (ok, clé de secours en clair ou message d'erreur). Ne lit JAMAIS les données de la personne."""
    import vip_crypto
    ent = {"X-Admin": secret_admin()}
    s, l = appel("GET", "/admin/liste", None, ent, url=url)
    if not l.get("ok"):
        return False, "Impossible de joindre le service."
    inst = [i for i in l["installations"] if i["personne_id"] == personne_id]
    if not inst:
        return False, "Cette personne n'a pas encore installé Jarvis."
    if inst[-1]["reponse"] != "oui":
        return False, "Cette personne a répondu NON : aucune copie n'existe, rien à récupérer."
    s, sv = appel("GET", "/admin/sauvegarde?install_id=" + inst[-1]["id"], None, ent, url=url)
    if not sv.get("ok") and not sv.get("copie_scellee"):
        return False, "Aucune sauvegarde trouvée pour cette personne."
    try:
        cle = vip_crypto.ouvrir_scelle(cle_maitre_privee, base64.b64decode(sv["copie_scellee"])).decode()
    except Exception:
        return False, "Ta clé maître ne permet pas d'ouvrir cette copie."
    return True, cle
