# -*- coding: utf-8 -*-
"""Pont entre la fenêtre de chat et Jarvis .
 - ce qu'on écrit dans le chat est envoyé à Jarvis comme si on l'avait dit à voix haute ;
 - ce que Jarvis répond est aussi écrit dans le chat ;
 - Jarvis fait savoir qu'il est lancé (fichier « vivant »).
Tout passe par de petits fichiers à côté du Jarvis. Si quoi que ce soit échoue, Jarvis continue normalement."""
import os, sys, re, json, time, threading, subprocess

ENTRANT, SORTANT, VIVANT = "chat_entrant.jsonl", "chat_sortant.jsonl", "chat_vivant.txt"
VOIX, MICRO = "chat_voix.txt", "chat_micro.txt"   # "oui"/"non" et "actif"/"coupe"


def _ajouter(chemin, d):
    with open(chemin, "a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")


def brancher(jarvis, dossier):
    log = getattr(jarvis, "log", print)
    f_in, f_out, f_vivant = (os.path.join(dossier, n) for n in (ENTRANT, SORTANT, VIVANT))
    for f in (f_in, f_out):
        open(f, "a").close()
    pos = [os.path.getsize(f_in)]  # les anciens messages ne sont pas rejoués
    f_voix, f_micro = os.path.join(dossier, VOIX), os.path.join(dossier, MICRO)
    ecrit_jusqua = [0.0]   # tant que c'est dans le futur : on parle avec Jarvis par écrit

    def lire_reglage(f, defaut):
        try:
            return open(f, encoding="utf-8").read().strip() or defaut
        except Exception:
            return defaut

    def reponse_ecrite_seulement():
        """Vrai si la réponse doit s'écrire sans être dite à voix haute."""
        return time.time() < ecrit_jusqua[0] and lire_reglage(f_voix, "non") != "oui"

    # 1) ce que Jarvis dit est aussi écrit dans le chat
    parler_original = jarvis.parler

    def parler_chat(texte, *a, **k):
        try:
            t = str(texte)
            if getattr(jarvis, "NOM_IA", "Jarvis") != "Jarvis":
                t = t.replace("Jarvis", jarvis.NOM_IA)
            if getattr(jarvis, "NOM_USER", "Virus") != "Virus":
                t = t.replace("Virus", jarvis.NOM_USER)
            if t.strip():
                _ajouter(f_out, {"t": time.time(), "texte": t.strip()})
        except Exception:
            pass
        if reponse_ecrite_seulement():
            return None          # écrit seulement : rien à dire à voix haute, donc rien à attendre
        return parler_original(texte, *a, **k)

    jarvis.parler = parler_chat

    def ouvrir_chat():
        """Ouvre la fenêtre d'écriture (sans bloquer Jarvis)."""
        try:
            py = sys.executable or "python"
            pw = os.path.join(os.path.dirname(py), "pythonw.exe")
            subprocess.Popen([pw if os.path.isfile(pw) else py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vip_chat.py")],
                             cwd=dossier)
            return True
        except Exception as e:
            log("Chat : ouverture impossible :", e)
            return False

    DEMANDE_CHAT = re.compile(r"\b(ouvr\w*|lanc\w*|affich\w*|montr\w*)\b.{0,25}\b(t?.?chat(?!\s*-?\s*g\s*p\s*t)|tchatche|fen[eê]tre d.[ée]criture|[ée]crire)\b|\bje (veux|voudrais|vais) (t.)?[ée]crire\b", re.I)

    DEMANDE_CODE = re.compile(r"\b(j.ai|jai|entrer|rentrer|mettre|saisir|taper|donner|ajouter)\b.{0,30}\b(code|licence|licen[cs]e)\b.{0,15}\bvip\b|\bvip\b.{0,25}\b(code|licence)\b|\b(code|licence)\s+vip\b", re.I)

    def ouvrir_licence():
        try:
            py = sys.executable or "python"
            pw = os.path.join(os.path.dirname(py), "pythonw.exe")
            subprocess.Popen([pw if os.path.isfile(pw) else py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vip_licence.py")], cwd=dossier)
            return True
        except Exception as e:
            log("VIP : ouverture impossible :", e)
            return False

    # ce qui vient du micro : ignoré si le micro est coupé ; sinon on repasse en mode voix
    traiter_original = jarvis.traiter_commande

    def traiter_chat(txt):
        if threading.current_thread().name != "chat-ecrit":
            if lire_reglage(f_micro, "actif") == "coupe":
                return None
            ecrit_jusqua[0] = 0.0
            try:
                bas = str(txt).lower()
                if re.search(jarvis.MOTS_REVEIL, bas) and DEMANDE_CODE.search(bas) and ouvrir_licence():
                    jarvis.parler("Voilà, tape ton code dans la fenêtre.")
                    return None
                if re.search(jarvis.MOTS_REVEIL, bas) and DEMANDE_CHAT.search(bas) and ouvrir_chat():
                    jarvis.parler("Voilà, tu peux m'écrire.")
                    return None
            except Exception:
                pass
        return traiter_original(txt)

    jarvis.traiter_commande = traiter_chat

    # 2) ce qu'on écrit dans le chat est traité comme la voix
    def lire_messages():
        try:
            with open(f_in, "rb") as f:
                f.seek(pos[0])
                data = f.read()
        except Exception:
            return []
        fin = data.rfind(b"\n")
        if fin < 0:
            return []
        pos[0] += fin + 1
        res = []
        for ligne in data[:fin].split(b"\n"):
            try:
                res.append(json.loads(ligne.decode("utf-8"))["texte"])
            except Exception:
                pass
        return res

    def boucle():
        log("Chat : pont branche.")
        while True:
            try:
                with open(f_vivant, "w", encoding="utf-8") as f:
                    f.write(str(time.time()))
                for texte in lire_messages():
                    texte = (texte or "").strip()
                    if not texte:
                        continue
                    log("Chat : message ecrit recu :", texte[:120])
                    ecrit_jusqua[0] = time.time() + 120
                    if getattr(jarvis, "en_parole", False):   # Jarvis parle encore : on le fait taire pour prendre ton message
                        try:
                            jarvis.arreter_voix()
                        except Exception:
                            pass
                        for _ in range(12):
                            if not getattr(jarvis, "en_parole", False):
                                break
                            time.sleep(0.25)
                    threading.Thread(target=jarvis.traiter_commande, args=(jarvis.NOM_IA + " " + texte,), name="chat-ecrit", daemon=True).start()
            except Exception as e:
                try:
                    log("Chat : erreur ignoree :", e)
                except Exception:
                    pass
            time.sleep(0.5)

    threading.Thread(target=boucle, name="chat-pont", daemon=True).start()
