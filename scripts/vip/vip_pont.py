# -*- coding: utf-8 -*-
"""Pont entre la fenêtre de chat et Jarvis .
 - ce qu'on écrit dans le chat est envoyé à Jarvis comme si on l'avait dit à voix haute ;
 - ce que Jarvis répond est aussi écrit dans le chat ;
 - Jarvis fait savoir qu'il est lancé (fichier « vivant »).
Tout passe par de petits fichiers à côté du Jarvis. Si quoi que ce soit échoue, Jarvis continue normalement."""
import os, sys, re, json, time, threading, subprocess

ENTRANT, SORTANT, VIVANT = "chat_entrant.jsonl", "chat_sortant.jsonl", "chat_vivant.txt"
VOIX, MICRO = "chat_voix.txt", "chat_micro.txt"   # "oui"/"non" et "actif"/"coupe"
FENETRE, FERMER = "chat_fenetre.txt", "chat_fermer.txt"   # la fenetre y ecrit qu'elle est ouverte ; on y ecrit pour lui demander de se fermer


def _ajouter(chemin, d):
    with open(chemin, "a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")


def brancher(jarvis, dossier):
    log = getattr(jarvis, "log", print)
    f_in, f_out, f_vivant = (os.path.join(dossier, n) for n in (ENTRANT, SORTANT, VIVANT))
    for f in (f_in, f_out):
        open(f, "a").close()
    derniere_phrase = ["", 0.0]   # evite de traiter deux fois le meme message d'affilee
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

    DEMANDE_CHAT = re.compile(r"\b(ouvr\w*|lanc\w*|affich\w*|montr\w*)\b.{0,25}\b(t?.?chat(?!\s*-?\s*g\s*p\s*t)|tchatche|fen[eê]tre d.[ée]criture|[ée]crire)\b|\bje (veux|voudrais|vais) (t.)?[ée]crire\b|\b(ouvr\w*|lanc\w*)[\s,]+(?:(?:la|le|une|ma|nouvelle|cette)[\s,]+)*discussion\b(?![\s,]+(?:libre|pr[ée]c|d[ée]j))", re.I)

    # « Jarvis, chat » (le mot anglais, tout seul) ouvre la fenetre ; « mon chat », « un chat » n'ouvrent rien
    CHAT_SEUL = re.compile(r"^\W*(?:le\s+)?(?:t?chat+e?|tchatche|shat)\W*$", re.I)
    FERMER_CHAT = re.compile(r"\b(ferm\w*|quitt\w*|enl[eè]v\w*|cache\w*|stoppe\w*|arr[eê]te\w*)\b.{0,20}\b(t?.?chat+e?|tchatche|fen[eê]tre d.[ée]criture|(?:la |ma |cette )?discussion)\b(?!\s*-?\s*g\s*p\s*t)", re.I)

    def chat_ouvert():
        try:
            return time.time() - os.path.getmtime(os.path.join(dossier, FENETRE)) < 3.0
        except Exception:
            return False

    def demande_ouvrir_chat(bas):
        if DEMANDE_CHAT.search(bas):
            return True
        reste = re.sub(jarvis.MOTS_REVEIL, " ", bas, flags=re.I).strip(" ,.!?;:'-")
        return bool(CHAT_SEUL.match(reste))

    def fermer_chat():
        try:
            with open(os.path.join(dossier, FERMER), "w", encoding="utf-8") as f:
                f.write(str(time.time()))
            return True
        except Exception as e:
            log("Chat : fermeture impossible :", e)
            return False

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
        try:        # « ferme le chat » marche a la voix comme par ecrit
            bas0 = str(txt).lower()
            if re.search(jarvis.MOTS_REVEIL, bas0) and FERMER_CHAT.search(bas0) and chat_ouvert():
                if fermer_chat():
                    jarvis.parler("C'est fermé.")
                    return None
        except Exception:
            pass
        if threading.current_thread().name != "chat-ecrit":
            if lire_reglage(f_micro, "actif") == "coupe":
                return None
            ecrit_jusqua[0] = 0.0
            try:
                bas = str(txt).lower()
                if re.search(jarvis.MOTS_REVEIL, bas) and DEMANDE_CODE.search(bas) and ouvrir_licence():
                    jarvis.parler("Voilà, tape ton code dans la fenêtre.")
                    return None
                if re.search(jarvis.MOTS_REVEIL, bas) and demande_ouvrir_chat(bas):
                    if chat_ouvert():
                        jarvis.parler("Le chat est déjà ouvert.")
                        return None
                    if ouvrir_chat():
                        jarvis.parler("Voilà, tu peux m'écrire.")
                        return None
            except Exception:
                pass
        return traiter_original(txt)

    jarvis.traiter_commande = traiter_chat

    # Micro : PC sans micro -> le chat ecrit s'ouvre tout seul ; PC avec micro -> on demande une fois ce que la personne prefere
    f_choix = os.path.join(dossier, "chat_choix.txt")   # "ecrit", "vocal" ou "les_deux"

    def demander_choix():
        try:
            py = sys.executable or "python"
            pw = os.path.join(os.path.dirname(py), "pythonw.exe")
            p = subprocess.Popen([pw if os.path.isfile(pw) else py, os.path.abspath(__file__), "choix", dossier,
                                  str(getattr(jarvis, "NOM_IA", "Jarvis"))], cwd=dossier)
            p.wait()
        except Exception as e:
            log("Chat : question du mode ignoree :", e)
        return lire_reglage(f_choix, "")

    def surveille_micro():
        detecter = getattr(jarvis, "_candidats_micro", None)
        if detecter is None:
            return
        time.sleep(8)               # on laisse Jarvis finir de demarrer
        sans_micro, demande_faite = False, False
        while True:
            try:
                if not detecter():
                    if not sans_micro:
                        sans_micro = True
                        if not chat_ouvert():
                            log("Chat : aucun micro detecte, j'ouvre la fenetre d'ecriture.")
                            if ouvrir_chat():
                                for _ in range(40):          # on attend que la fenetre soit la, pour qu'elle affiche le message
                                    if chat_ouvert():
                                        break
                                    time.sleep(0.25)
                                jarvis.parler("Je n'ai détecté aucun micro, donc je t'ouvre le chat écrit.")
                else:
                    sans_micro = False
                    if not demande_faite:
                        demande_faite = True
                        choix = lire_reglage(f_choix, "")
                        if choix not in ("ecrit", "vocal", "les_deux"):
                            choix = demander_choix()
                        if choix in ("ecrit", "les_deux") and not chat_ouvert():
                            ouvrir_chat()
            except Exception as e:
                try:
                    log("Chat : verification du micro ignoree :", e)
                except Exception:
                    pass
            time.sleep(60)

    threading.Thread(target=surveille_micro, name="chat-micro", daemon=True).start()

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
                    if texte == derniere_phrase[0] and time.time() - derniere_phrase[1] < 8:
                        log("Chat : meme message deja traite, ignore :", texte[:60])
                        continue
                    derniere_phrase[0], derniere_phrase[1] = texte, time.time()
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


def _fenetre_choix(dossier, nom):
    """Petite fenetre : chat ecrit, vocal, ou les deux. Le choix est garde dans chat_choix.txt."""
    import tkinter as tk
    w = tk.Tk()
    w.title(nom)
    w.attributes("-topmost", True)
    w.resizable(False, False)
    tk.Label(w, text="Comment veux-tu me parler ?", font=("Segoe UI", 13, "bold"), padx=24, pady=14).pack()
    tk.Label(w, text="Tu pourras toujours dire « chat » pour ouvrir la fenêtre d'écriture.", font=("Segoe UI", 9), padx=24).pack()

    def choisir(v):
        try:
            with open(os.path.join(dossier, "chat_choix.txt"), "w", encoding="utf-8") as f:
                f.write(v)
        except Exception:
            pass
        w.destroy()

    ligne = tk.Frame(w, pady=16)
    ligne.pack()
    for texte, v in (("Chat écrit", "ecrit"), ("Vocal", "vocal"), ("Les deux", "les_deux")):
        tk.Button(ligne, text=texte, width=12, pady=6, command=lambda v=v: choisir(v)).pack(side="left", padx=8)
    w.update_idletasks()
    w.geometry("+%d+%d" % ((w.winfo_screenwidth() - w.winfo_width()) // 2, (w.winfo_screenheight() - w.winfo_height()) // 3))
    w.mainloop()


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "choix":
        _fenetre_choix(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "Jarvis")
