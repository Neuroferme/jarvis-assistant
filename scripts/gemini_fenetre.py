# -*- coding: utf-8 -*-
"""Fenetre « Cle Gemini » : on colle la cle, elle est testee puis gardee sur ce PC.
Lancee par l'icone du bureau ou par la voix : « mets ma cle Gemini »."""
import os, sys, json, threading, queue
ICI = os.path.dirname(os.path.abspath(__file__))
if ICI not in sys.path:
    sys.path.insert(0, ICI)
if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]):
    os.environ["JARVIS_INSTALL"] = sys.argv[1]
import tkinter as tk
import gemini_cle

FOND, CARTE, TEXTE, DISCRET, CYAN, VERT, ROUGE, AMBRE = "#0d1117", "#151b26", "#e8edf5", "#8b97ab", "#3aa0ff", "#3ddc84", "#ff6b6b", "#f5b942"


def nom_assistant():
    try:
        with open(os.path.join(gemini_cle.dossier(), "reglages_assistant.json"), encoding="utf-8") as f:
            return json.load(f).get("nom_assistant") or "Jarvis"
    except Exception:
        return "Jarvis"


class Fenetre:
    def __init__(self):
        self.nom = nom_assistant()
        self.w = tk.Tk()
        self.w.title("Clé Gemini pour %s" % self.nom)
        self.w.configure(bg=FOND)
        self.w.geometry("640x430")
        self.w.resizable(False, False)
        tk.Label(self.w, text="Clé Gemini pour %s" % self.nom, font=("Segoe UI", 20, "bold"), bg=FOND, fg=TEXTE).pack(pady=(22, 4))
        tk.Label(self.w, text="Avec cette clé gratuite, %s peut discuter même quand LM Studio n'est pas là.\n"
                 "La clé reste sur ce PC. Elle n'est jamais envoyée à personne d'autre." % self.nom,
                 font=("Segoe UI", 11), bg=FOND, fg=DISCRET, justify="center").pack(pady=(0, 12))
        self.etat_actuel = tk.Label(self.w, text="", font=("Segoe UI", 11, "bold"), bg=FOND, fg=AMBRE)
        self.etat_actuel.pack(pady=(0, 8))
        cadre = tk.Frame(self.w, bg=CARTE, highlightbackground="#243044", highlightthickness=2)
        cadre.pack(padx=30, fill="x")
        self.var = tk.StringVar()
        self.entree = tk.Entry(cadre, textvariable=self.var, font=("Consolas", 13), bg=FOND, fg=TEXTE, insertbackground=TEXTE, bd=0, show="•")
        self.entree.pack(fill="x", padx=12, pady=14)
        self.voir = tk.IntVar(value=0)
        tk.Checkbutton(self.w, text="Voir la clé", variable=self.voir, command=self.basculer, bg=FOND, fg=DISCRET, selectcolor=CARTE,
                       activebackground=FOND, activeforeground=TEXTE, font=("Segoe UI", 10)).pack(anchor="w", padx=30, pady=(6, 0))
        barre = tk.Frame(self.w, bg=FOND)
        barre.pack(pady=14)
        self.b_coller = self.bouton(barre, "Coller", self.coller, "#243044")
        self.b_valider = self.bouton(barre, "Valider", self.valider, "#2f7de1")
        self.b_retirer = self.bouton(barre, "Retirer la clé", self.retirer, "#243044")
        for b in (self.b_coller, self.b_valider, self.b_retirer):
            b.pack(side="left", padx=8)
        self.message = tk.Label(self.w, text="", font=("Segoe UI", 12), bg=FOND, fg=TEXTE, wraplength=580, justify="center")
        self.message.pack(pady=8)
        self.file = queue.Queue()
        self.maj_etat()
        self.entree.focus_set()
        self.w.after(150, self.surveiller)
        self.w.bind("<Return>", lambda e: self.valider())

    def bouton(self, parent, texte, cmd, couleur):
        return tk.Button(parent, text=texte, command=cmd, font=("Segoe UI", 12, "bold"), bg=couleur, fg="white", activebackground=couleur,
                         activeforeground="white", bd=0, padx=18, pady=8, cursor="hand2")

    def maj_etat(self):
        if gemini_cle.lire_cle():
            self.etat_actuel.config(text="Une clé est déjà enregistrée sur ce PC.", fg=VERT)
            self.b_retirer.config(state="normal")
        else:
            self.etat_actuel.config(text="Aucune clé enregistrée pour le moment.", fg=AMBRE)
            self.b_retirer.config(state="disabled")

    def basculer(self):
        self.entree.config(show="" if self.voir.get() else "•")

    def dire(self, texte, couleur=TEXTE):
        self.message.config(text=texte, fg=couleur)

    def coller(self):
        try:
            self.var.set(self.w.clipboard_get().strip())
            self.dire("Clé collée. Clique sur Valider.", DISCRET)
        except tk.TclError:
            self.dire("Rien à coller : copie d'abord la clé.", AMBRE)

    def valider(self):
        cle = self.var.get().strip()
        if not cle:
            self.dire("Colle d'abord la clé.", AMBRE)
            return
        self.b_valider.config(state="disabled")
        self.dire("Je vérifie la clé…", DISCRET)

        def tache():
            ok, msg = gemini_cle.tester_cle(cle)
            self.file.put((ok, msg, cle))
        threading.Thread(target=tache, daemon=True).start()

    def surveiller(self):
        try:
            while True:
                ok, msg, cle = self.file.get_nowait()
                self.fin(ok, msg, cle)
        except queue.Empty:
            pass
        self.w.after(150, self.surveiller)

    def fin(self, ok, msg, cle):
        self.b_valider.config(state="normal")
        if not ok:
            self.dire(msg, ROUGE)
            return
        try:
            gemini_cle.enregistrer_cle(cle)
        except Exception:
            self.dire("La clé est bonne, mais je n'ai pas pu la ranger sur ce PC.", ROUGE)
            return
        self.var.set("")
        self.maj_etat()
        self.dire(msg + " Elle est rangée sur ce PC. Tu peux fermer cette fenêtre.", VERT)

    def retirer(self):
        gemini_cle.retirer_cle()
        self.maj_etat()
        self.dire("La clé a été retirée de ce PC.", DISCRET)


if __name__ == "__main__":
    Fenetre().w.mainloop()
