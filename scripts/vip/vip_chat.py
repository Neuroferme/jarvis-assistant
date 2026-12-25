# -*- coding: utf-8 -*-
"""Fenêtre de chat de Jarvis S'ouvre toute seule, même si Jarvis n'est pas lancé.
Ce qu'on écrit est envoyé à Jarvis (par le pont vip_pont) et ses réponses s'affichent ici."""
import os, sys, json, time
import tkinter as tk

ICI = os.path.dirname(os.path.abspath(__file__))
if ICI not in sys.path:
    sys.path.insert(0, ICI)
from vip_ui import *

DOSSIER = os.path.dirname(os.path.dirname(ICI))   # dossier de l'assistant (celui de reglages_assistant.json)
FICHIER = os.path.join(DOSSIER, "chat_messages.json")
F_IN = os.path.join(DOSSIER, "chat_entrant.jsonl")
F_OUT = os.path.join(DOSSIER, "chat_sortant.jsonl")
F_VIVANT = os.path.join(DOSSIER, "chat_vivant.txt")
F_VOIX = os.path.join(DOSSIER, "chat_voix.txt")
F_MICRO = os.path.join(DOSSIER, "chat_micro.txt")
F_FENETRE = os.path.join(DOSSIER, "chat_fenetre.txt")     # la fenetre y ecrit qu'elle est ouverte (Jarvis ne la rouvre pas en double)
F_FERMER = os.path.join(DOSSIER, "chat_fermer.txt")       # « ferme le chat » : Jarvis y ecrit l'heure de la demande
def _nom():
    try:
        n = json.load(open(os.path.join(DOSSIER, "reglages_assistant.json"), encoding="utf-8")).get("nom_assistant")
        return str(n).strip() or "Jarvis"
    except Exception:
        return "Jarvis"


NOM_ASSISTANT = _nom()


def lire():
    try:
        return json.load(open(FICHIER, encoding="utf-8"))
    except Exception:
        return []


def lire_reglage(f, defaut):
    try:
        return open(f, encoding="utf-8").read().strip() or defaut
    except Exception:
        return defaut


def ecrire_reglage(f, v):
    try:
        open(f, "w", encoding="utf-8").write(v)
    except Exception:
        pass


def ecrire(liste):
    tmp = FICHIER + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(liste[-200:], f, ensure_ascii=False, indent=1)
    os.replace(tmp, FICHIER)


class Chat:
    def __init__(self):
        w = self.w = tk.Tk()
        w.title(NOM_ASSISTANT + " - Écrire")
        w.configure(bg=FOND)
        w.geometry("560x700")
        w.minsize(540, 520)
        w.resizable(True, True)
        self.msgs = lire()
        self.demarre = time.time()
        h = tk.Frame(w, bg=FOND)
        h.pack(fill="x", padx=20, pady=(18, 8))
        av = tk.Canvas(h, width=54, height=54, bg=FOND, highlightthickness=0)
        av.pack(side="left")
        av.create_oval(3, 3, 51, 51, fill=CARTE, outline=CYAN, width=3)
        av.create_oval(19, 18, 25, 24, fill=CYAN, outline="")
        av.create_oval(29, 18, 35, 24, fill=CYAN, outline="")
        av.create_arc(17, 26, 37, 42, start=200, extent=140, style="arc", outline=CYAN, width=2)
        t = tk.Frame(h, bg=FOND)
        t.pack(side="left", padx=12)
        tk.Label(t, text=NOM_ASSISTANT, font=(POLICE, 18, "bold"), bg=FOND, fg=TEXTE).pack(anchor="w")
        self.etat = tk.Label(t, text="● ...", font=(POLICE, 10), bg=FOND, fg=AMBRE)
        self.etat.pack(anchor="w")
        cadre = tk.Frame(w, bg=CARTE, highlightbackground=BORD, highlightthickness=2)
        self.txt = tk.Text(cadre, bg=CARTE, fg=TEXTE, font=(POLICE, 12), bd=0, wrap="word", padx=14, pady=12, state="disabled", cursor="arrow")
        self.txt.pack(fill="both", expand=True)
        self.txt.tag_configure("moi", foreground="#9ec1ff", spacing1=8, spacing3=2, lmargin1=80, lmargin2=80, justify="right")
        self.txt.tag_configure("lui", foreground=TEXTE, spacing1=8, spacing3=2, rmargin=80)
        self.txt.tag_configure("info", foreground=DISCRET, justify="center", spacing1=8)
        s = tk.Frame(w, bg=FOND)
        self.champ = Champ(s, largeur=390, fond=FOND)
        self.champ.pack(side="left")
        self.champ.entree.bind("<Return>", lambda e: self.envoyer())
        Bouton(s, "Envoyer", self.envoyer, "vert", largeur=120, hauteur=46).pack(side="left", padx=(10, 0))
        r = tk.Frame(w, bg=FOND)
        self.c_voix = Choix(r, "Voix", rond=False, largeur=150, fond=FOND, commande=self.basculer_voix)
        self.c_ecrit = Choix(r, "Écrit", rond=False, largeur=150, fond=FOND, commande=lambda c: None)
        for c in (self.c_voix, self.c_ecrit):
            c.pack(side="left")
        self.c_voix.mettre(lire_reglage(F_VOIX, "non") == "oui")
        self.c_ecrit.mettre(True)
        b = tk.Frame(w, bg=FOND)
        self.b_micro = Bouton(b, "Micro : activé", self.micro, "gris", largeur=170, hauteur=42)
        self.b_micro.pack(side="left")
        self.micro_on = lire_reglage(F_MICRO, "actif") != "coupe"
        self.b_micro.texte = "Micro : activé" if self.micro_on else "Micro : coupé"
        self.b_micro.dessiner()
        # les boutons du bas sont posés en premier : ils restent toujours visibles, même si l'écran est petit
        b.pack(side="bottom", fill="x", padx=20, pady=10)
        r.pack(side="bottom", fill="x", padx=20, pady=6)
        s.pack(side="bottom", fill="x", padx=20, pady=(12, 6))
        cadre.pack(padx=20, fill="both", expand=True)
        self.pos_out = os.path.getsize(F_OUT) if os.path.exists(F_OUT) else 0
        self.afficher_tout()
        self.champ.entree.focus_set()
        self.sonder()

    def afficher_tout(self):
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        if not self.msgs:
            self.txt.insert("end", "Écris ton message ci-dessous.\n", "info")
        for m in self.msgs:
            self.txt.insert("end", m["texte"] + "\n", "moi" if m["de"] == "moi" else ("info" if m["de"] == "info" else "lui"))
        self.txt.configure(state="disabled")
        self.txt.see("end")

    def info(self, texte):
        self.msgs.append({"de": "info", "texte": texte, "date": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.afficher_tout()

    def jarvis_vivant(self):
        try:
            return time.time() - float(open(F_VIVANT, encoding="utf-8").read().strip()) < 6
        except Exception:
            return False

    def envoyer(self):
        texte = self.champ.var.get().strip()
        if not texte:
            return
        if not self.jarvis_vivant():
            self.info(NOM_ASSISTANT + " n'est pas lancé. Lance-le, puis envoie ton message.")
            return
        self.champ.var.set("")
        self.msgs.append({"de": "moi", "texte": texte, "date": time.strftime("%Y-%m-%d %H:%M:%S")})
        ecrire(self.msgs)
        try:
            with open(F_IN, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.time(), "texte": texte}, ensure_ascii=False) + "\n")
        except Exception:
            self.info("Je n'ai pas pu envoyer ce message.")
        self.afficher_tout()

    def sonder(self):
        """Toutes les 0,4 s : regarde si Jarvis a répondu, et si Jarvis est lancé."""
        try:
            ecrire_reglage(F_FENETRE, str(time.time()))
            if float(lire_reglage(F_FERMER, "0")) > self.demarre:      # « ferme le chat » dit apres l'ouverture de cette fenetre
                self.w.destroy()
                return
        except Exception:
            pass
        try:
            vivant = self.jarvis_vivant()
            self.etat.configure(text="● " + NOM_ASSISTANT + " est là" if vivant else "● " + NOM_ASSISTANT + " n'est pas lancé", fg="#3ddc84" if vivant else AMBRE)
            nouveau = False
            if os.path.exists(F_OUT):
                with open(F_OUT, "rb") as f:
                    f.seek(self.pos_out)
                    data = f.read()
                fin = data.rfind(b"\n")
                if fin >= 0:
                    self.pos_out += fin + 1
                    for ligne in data[:fin].split(b"\n"):
                        try:
                            t = json.loads(ligne.decode("utf-8"))["texte"]
                        except Exception:
                            continue
                        self.msgs.append({"de": "lui", "texte": t, "date": time.strftime("%Y-%m-%d %H:%M:%S")})
                        nouveau = True
            if nouveau:
                ecrire(self.msgs)
                self.afficher_tout()
        except Exception:
            pass
        self.w.after(400, self.sonder)

    def micro(self):
        self.micro_on = not self.micro_on
        self.b_micro.texte = "Micro : activé" if self.micro_on else "Micro : coupé"
        self.b_micro.dessiner()
        ecrire_reglage(F_MICRO, "actif" if self.micro_on else "coupe")

    def basculer_voix(self, case):
        case.mettre(not case.coche)
        ecrire_reglage(F_VOIX, "oui" if case.coche else "non")

    def lancer(self):
        self.w.mainloop()


if __name__ == "__main__":
    Chat().lancer()
