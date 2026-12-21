# -*- coding: utf-8 -*-
"""Fenêtre d'installation de Jarvis : nom, dépannage oui/non, case VIP + code.
ouvrir_installation(verifier_code) -> dict {nom, reponse('oui'|'non'), vip(bool), code(str)} ou None si fermée.
verifier_code(code) -> (ok: bool, message: str)  (fourni par le service en ligne ; ici remplaçable pour les tests)."""
import tkinter as tk
from vip_ui import *

AVERT_NON = "Si tu perds tes clés, tu ne récupéreras plus jamais ton historique, ta mémoire ni tes réglages. Personne ne pourra les retrouver, pas même le concepteur."
INFO_OUI = "Le concepteur pourra te rendre ton historique, ta mémoire, tes réglages et tes fichiers. Il ne lit jamais tes discussions."
INFO_VIP = "Le concepteur peut te dépanner si tu perds tes clés."
PHRASE_NOM = "Ton nom est enregistré chez le concepteur pour pouvoir te dépanner."


class Installation:
    def __init__(self, verifier_code, racine=None):
        self.verifier_code = verifier_code
        self.res = None
        self.vip_ok, self.code = False, ""
        self.rep = None  # 'oui' / 'non'
        self.w = tk.Toplevel(racine) if racine else tk.Tk()
        w = self.w
        w.title("Installation de Jarvis")
        w.configure(bg=FOND)
        w.geometry("760x700")
        w.resizable(False, False)
        tk.Label(w, text="Bienvenue", font=(POLICE, 22, "bold"), bg=FOND, fg=TEXTE).pack(anchor="w", padx=34, pady=(26, 0))
        tk.Label(w, text="Installation de ton assistant", font=(POLICE, 12), bg=FOND, fg=DISCRET).pack(anchor="w", padx=34, pady=(2, 14))
        self.carte = tk.Canvas(w, bg=FOND, highlightthickness=0, width=692, height=470)
        self.carte.pack(padx=34)
        rr(self.carte, 2, 2, 690, 468, 22, fill=CARTE, outline=BORD, width=2)
        f = tk.Frame(self.carte, bg=CARTE)
        self.carte.create_window(346, 235, window=f, width=640, height=430)
        tk.Label(f, text="Ton prénom ou ton nom", font=(POLICE, 12, "bold"), bg=CARTE, fg=TEXTE).pack(anchor="w", pady=(6, 6))
        self.nom = Champ(f, largeur=420)
        self.nom.pack(anchor="w")
        self.nom.var.trace_add("write", lambda *a: self.maj())
        tk.Label(f, text=PHRASE_NOM, font=(POLICE, 10), bg=CARTE, fg=DISCRET).pack(anchor="w", pady=(6, 14))
        # bloc oui/non (caché quand un code VIP est accepté)
        self.zone = tk.Frame(f, bg=CARTE)
        self.zone.pack(fill="x")
        self.bloc = tk.Frame(self.zone, bg=CARTE)
        self.bloc.pack(fill="x")
        tk.Label(self.bloc, text="Si tu perds tes clés, le concepteur peut-il te dépanner ?", font=(POLICE, 12, "bold"), bg=CARTE, fg=TEXTE).pack(anchor="w")
        self.c_oui = Choix(self.bloc, "Oui, j’autorise le concepteur à me dépanner si je perds mes clés", commande=lambda c: self.choisir("oui"), largeur=620)
        self.c_oui.pack(anchor="w", pady=(8, 0))
        self.i_oui = tk.Label(self.bloc, text=INFO_OUI, font=(POLICE, 10), bg=CARTE, fg=DISCRET, wraplength=580, justify="left")
        self.c_non = Choix(self.bloc, "Non, je n’autorise pas", commande=lambda c: self.choisir("non"), largeur=620)
        self.c_non.pack(anchor="w", pady=(8, 0))
        self.i_non = tk.Label(self.bloc, text=AVERT_NON, font=(POLICE, 10, "bold"), bg=CARTE, fg="#ff6b5e", wraplength=580, justify="left")
        # bloc VIP accepté
        self.bloc_vip = tk.Label(self.zone, text="✔ Code VIP accepté.  " + INFO_VIP, font=(POLICE, 12, "bold"), bg=CARTE, fg="#3ddc84", wraplength=600, justify="left")
        # case VIP
        self.c_vip = Choix(f, "VIP", rond=False, largeur=200, commande=self.clic_vip)
        self.c_vip.pack(side="bottom", anchor="w", pady=(0, 2))
        self.b_ok = Bouton(w, "Continuer", self.valider, "vert", largeur=200, hauteur=50)
        self.b_ok.pack(anchor="e", padx=34, pady=18)
        self.maj()
        w.protocol("WM_DELETE_WINDOW", self.fermer)

    # --- logique ---
    def choisir(self, rep):
        self.rep = rep
        self.c_oui.mettre(rep == "oui")
        self.c_non.mettre(rep == "non")
        self.i_oui.pack_forget()
        self.i_non.pack_forget()
        (self.i_oui if rep == "oui" else self.i_non).pack(anchor="w", padx=36, pady=(4, 0), after=(self.c_oui if rep == "oui" else self.c_non))
        self.maj()

    def clic_vip(self, c):
        if self.vip_ok:  # décocher = retour à la fenêtre normale
            self.vip_ok, self.code = False, ""
            c.mettre(False)
            self.bloc_vip.pack_forget()
            self.bloc.pack(fill="x")
            self.maj()
            return
        c.mettre(True)
        self.popup_code()

    def popup_code(self):
        p = tk.Toplevel(self.w)
        self.p = p
        p.title("Code VIP")
        p.configure(bg=CARTE)
        p.geometry("560x290")
        p.resizable(False, False)
        p.transient(self.w)
        p.grab_set() if not getattr(self, "_demo", False) else None
        tk.Label(p, text="Code VIP", font=(POLICE, 18, "bold"), bg=CARTE, fg=TEXTE).pack(pady=(22, 2))
        tk.Label(p, text="Tape le code que le concepteur t’a donné.", font=(POLICE, 11), bg=CARTE, fg=DISCRET).pack()
        self.champ = Champ(p, largeur=470, police=("Consolas", 15), fond=CARTE)
        self.champ.pack(pady=14)
        self.champ.var.trace_add("write", self._fmt)
        self.msg = tk.Label(p, text="", font=(POLICE, 10, "bold"), bg=CARTE, fg="#ff6b5e")
        self.msg.pack()
        bar = tk.Frame(p, bg=CARTE)
        bar.pack(pady=10)
        Bouton(bar, "Annuler", self.annuler_code, "gris", largeur=150, hauteur=42, fond=CARTE).pack(side="left", padx=8)
        Bouton(bar, "Valider", self.valider_code, "bleu", largeur=150, hauteur=42, fond=CARTE).pack(side="left", padx=8)
        p.protocol("WM_DELETE_WINDOW", self.annuler_code)
        self.champ.entree.focus_set()

    def _fmt(self, *a):
        v = self.champ.var.get()
        n = formater_code(v)
        if n != v:
            self.champ.var.set(n)
            self.champ.entree.icursor("end")

    def annuler_code(self):
        self.c_vip.mettre(False)
        self.p.destroy()

    def valider_code(self):
        code = self.champ.var.get()
        if len(code.replace("-", "")) != 25:
            self.msg.configure(text="Le code a 25 caractères (5 groupes de 5).")
            return
        ok, message = self.verifier_code(code)
        if ok:
            self.vip_ok, self.code, self.rep = True, code, "oui"
            self.p.destroy()
            self.bloc.pack_forget()
            self.bloc_vip.pack(anchor="w", pady=(4, 0))
            self.maj()
        else:  # mauvais code : retour à la fenêtre normale (oui/non)
            self.msg.configure(text=message or "Code refusé.")
            self.w.after(1600, self._refus)

    def _refus(self):
        self.c_vip.mettre(False)
        try:
            self.p.destroy()
        except Exception:
            pass

    def maj(self):
        ok = bool(self.nom.var.get().strip()) and (self.vip_ok or self.rep in ("oui", "non"))
        self.b_ok.etat(ok)

    def valider(self):
        if not self.b_ok.actif:
            return
        self.res = {"nom": self.nom.var.get().strip(), "reponse": self.rep, "vip": self.vip_ok, "code": self.code}
        self.w.destroy()

    def fermer(self):
        self.res = None
        self.w.destroy()


def ouvrir_installation(verifier_code, racine=None):
    f = Installation(verifier_code, racine)
    (f.w.wait_window() if racine else f.w.mainloop())
    return f.res


if __name__ == "__main__":
    print(ouvrir_installation(lambda c: (c == "AAAAA-BBBBB-CCCCC-DDDDD-EEEEE", "Ce code n’est pas bon.")))
