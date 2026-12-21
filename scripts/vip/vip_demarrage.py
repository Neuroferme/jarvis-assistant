# -*- coding: utf-8 -*-
"""Premier démarrage de Jarvis : fenêtre d'installation (nom, Oui/Non, code VIP),
enregistrement auprès du service en ligne, puis Jarvis démarre normalement.
Rien d'autre n'est modifié : ni l'historique, ni la mémoire, ni les réglages."""
import os, sys, json, time

ICI = os.path.dirname(os.path.abspath(__file__))
if ICI not in sys.path:
    sys.path.insert(0, ICI)


def _lire(chemin):
    try:
        return json.load(open(chemin, encoding="utf-8"))
    except Exception:
        return None


def _ecrire(chemin, d):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, chemin)


def premiere_installation(dossier, log=print):
    """-> profil (dict) ou None. Ne lève jamais d'erreur : si quoi que ce soit se passe mal, Jarvis démarre quand même."""
    try:
        import vip_install, vip_client
        chemin = os.path.join(dossier, "vip_profil.json")
        profil = _lire(chemin)
        if profil is None:
            res = vip_install.ouvrir_installation(vip_client.verifier_code)
            if res is None:
                log("VIP : fenêtre d'installation fermée sans réponse, on la reproposera au prochain démarrage.")
                return None
            profil = {"nom": res["nom"], "reponse": res["reponse"], "vip": bool(res["vip"]), "code": res["code"] if res["vip"] else "",
                      "enregistre": False, "date": time.strftime("%Y-%m-%d %H:%M:%S")}
            _ecrire(chemin, profil)
        if not profil.get("enregistre"):
            ok, inst = vip_client.enregistrer(profil["nom"], profil["reponse"], profil["vip"], profil.get("code", ""))
            if ok:
                profil.update({"enregistre": True, "install_id": inst["install_id"], "token": inst["token"]})
                profil.pop("code", None)  # le code VIP n'est plus gardé en clair une fois enregistré
                _ecrire(chemin, profil)
                log("VIP : installation enregistrée chez le concepteur (%s, %s)." % (profil["nom"], "VIP" if profil["vip"] else profil["reponse"]))
            else:
                log("VIP : enregistrement impossible pour l'instant (pas de connexion ?), nouvel essai au prochain démarrage.")
        return profil
    except Exception as e:
        log("VIP : erreur ignorée :", e)
        return None


def reouvrir(dossier, log=print):
    """Rouvre la fenêtre pour entrer un code VIP plus tard (« Oui » déjà répondu). Si la fenêtre est fermée sans réponse,
    l'ancien profil est remis tel quel : rien n'est perdu."""
    chemin = os.path.join(dossier, "vip_profil.json")
    ancien = _lire(chemin)
    if ancien and ancien.get("vip"):
        log("VIP : cette installation est déjà VIP.")
        return ancien
    try:
        if ancien is not None:
            os.replace(chemin, os.path.join(dossier, "vip_profil_ancien.json"))
    except Exception as e:
        log("VIP : impossible de rouvrir la fenêtre :", e)
        return ancien
    profil = premiere_installation(dossier, log)
    if profil is None and ancien is not None:     # fenêtre fermée sans réponse : on remet l'ancien profil
        try:
            _ecrire(chemin, ancien)
        except Exception:
            pass
        return ancien
    return profil
