# -*- coding: utf-8 -*-
"""Cree une image via des services en ligne gratuits (aucune carte graphique necessaire).
1) FLUX (Hugging Face) : le meilleur  2) Pollinations : secours.
Usage : python gen_image_web.py "description" "chemin_de_sortie.png"
Sortie : code 0 si l'image est enregistree, 1 sinon. Bibliotheque standard seulement."""
import sys, os, json, time, random, urllib.parse, urllib.request

FLUX = "https://black-forest-labs-flux-1-schnell.hf.space"
POLLINATIONS = "https://image.pollinations.ai/prompt/{p}?width=768&height=768&nologo=true"
UA = {"User-Agent": "Mozilla/5.0"}


def _ouvrir(req, delai):
    with urllib.request.urlopen(req, timeout=delai) as r:
        return r.read(), (r.headers.get("Content-Type") or "").lower()


def verifier_image(data, type_):
    if not type_.startswith("image/") or len(data) < 2000:
        raise ValueError("reponse inattendue")
    return data


def flux(demande, base=FLUX, delai=90):
    corps = json.dumps({"data": [demande, random.randint(0, 2147483647), True, 768, 768, 4]}).encode()
    req = urllib.request.Request(base + "/gradio_api/call/infer", data=corps, method="POST",
                                 headers=dict(UA, **{"Content-Type": "application/json"}))
    event = json.loads(_ouvrir(req, 30)[0])["event_id"]
    texte, _ = _ouvrir(urllib.request.Request(base + "/gradio_api/call/infer/" + event, headers=UA), delai)
    evenement, url = "", None
    for ligne in texte.decode("utf-8", "replace").splitlines():
        if ligne.startswith("event:"):
            evenement = ligne[6:].strip()
        elif ligne.startswith("data:") and evenement == "complete":
            res = json.loads(ligne[5:].strip())
            url = (res[0] or {}).get("url") or (base + "/gradio_api/file=" + res[0]["path"])
    if not url:
        raise ValueError("FLUX : pas d'image (service plein ?)")
    return verifier_image(*_ouvrir(urllib.request.Request(url, headers=UA), 60))


def pollinations(demande, delai=60):
    url = POLLINATIONS.format(p=urllib.parse.quote(demande))
    return verifier_image(*_ouvrir(urllib.request.Request(url, headers=UA), delai))


def creer(demande, sortie):
    for nom, f in (("FLUX", flux), ("Pollinations", pollinations), ("Pollinations", pollinations)):
        try:
            data = f(demande)
            dossier = os.path.dirname(sortie)
            if dossier:
                os.makedirs(dossier, exist_ok=True)
            tmp = sortie + ".tmp"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, sortie)
            print("image creee par", nom)
            return True
        except Exception as e:
            print(nom, "a echoue :", e)
            time.sleep(2)
    return False


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(2)
    sys.exit(0 if creer(sys.argv[1], sys.argv[2]) else 1)
