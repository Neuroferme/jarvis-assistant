# -*- coding: utf-8 -*-
"""Petits éléments d'interface (sombre, arrondi) partagés par les fenêtres VIP de Jarvis."""
import tkinter as tk

FOND, CARTE, BORD = "#0d1117", "#151b26", "#243044"
TEXTE, DISCRET = "#e6edf3", "#8b96a8"
BLEU, BLEU_S, VERT, VERT_S, ROUGE, ROUGE_S, GRIS, AMBRE, CYAN = "#2f6fed", "#4682ff", "#1f9d55", "#2bb566", "#c9372c", "#e0483c", "#3a4252", "#f2b13a", "#35d0ff"
POLICE = "Segoe UI"


def rr(c, x1, y1, x2, y2, r, **kw):
    r = max(1, min(r, (x2 - x1) // 2, (y2 - y1) // 2))
    p = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1, x1 + r, y1]
    return c.create_polygon(p, smooth=True, **kw)


def formater_code(texte):
    """Garde lettres+chiffres, met en majuscules, 25 caractères max, groupes de 5 séparés par des tirets."""
    s = "".join(ch for ch in texte.upper() if ch.isalnum())[:25]
    return "-".join(s[i:i + 5] for i in range(0, len(s), 5))


class Bouton(tk.Canvas):
    COUL = {"bleu": (BLEU, BLEU_S), "vert": (VERT, VERT_S), "rouge": (ROUGE, ROUGE_S), "gris": (GRIS, "#4a5366")}

    def __init__(self, parent, texte, commande=None, style="bleu", largeur=170, hauteur=46, fond=FOND):
        super().__init__(parent, width=largeur, height=hauteur, bg=fond, highlightthickness=0, cursor="hand2")
        self.texte, self.style, self.cmd, self.l, self.h, self.survol, self.actif = texte, style, commande, largeur, hauteur, False, True
        self.bind("<Enter>", lambda e: self._s(True))
        self.bind("<Leave>", lambda e: self._s(False))
        self.bind("<ButtonRelease-1>", self._clic)
        self.dessiner()

    def _s(self, v):
        self.survol = v
        self.dessiner()

    def _clic(self, e):
        if self.actif and self.cmd and 0 <= e.x <= self.l and 0 <= e.y <= self.h:
            self.cmd()

    def etat(self, actif):
        self.actif = actif
        self.dessiner()

    def dessiner(self):
        self.delete("all")
        c1, c2 = self.COUL[self.style]
        fond = (c2 if self.survol else c1) if self.actif else "#232b3a"
        rr(self, 2, 2, self.l - 2, self.h - 2, self.h // 2, fill=fond, outline="")
        self.create_text(self.l // 2, self.h // 2, text=self.texte, font=(POLICE, 11, "bold"), fill="#ffffff" if self.actif else "#667085")
        super().configure(cursor="hand2" if self.actif else "arrow")


class Champ(tk.Canvas):
    """Champ de saisie sur fond arrondi."""

    def __init__(self, parent, largeur=400, hauteur=44, police=(POLICE, 13), fond=CARTE, **kw):
        super().__init__(parent, width=largeur, height=hauteur, bg=fond, highlightthickness=0)
        rr(self, 1, 1, largeur - 1, hauteur - 1, 14, fill=FOND, outline=BORD, width=2)
        self.var = tk.StringVar()
        self.entree = tk.Entry(self, textvariable=self.var, font=police, bg=FOND, fg=TEXTE, insertbackground=TEXTE, bd=0, highlightthickness=0, **kw)
        self.create_window(largeur // 2, hauteur // 2, window=self.entree, width=largeur - 28, height=hauteur - 14)


class Choix(tk.Canvas):
    """Une ligne à cocher (rond = un seul choix possible, carré = case)."""

    def __init__(self, parent, texte, rond=True, largeur=520, hauteur=34, fond=CARTE, couleur=TEXTE, commande=None):
        super().__init__(parent, width=largeur, height=hauteur, bg=fond, highlightthickness=0, cursor="hand2")
        self.texte, self.rond, self.l, self.h, self.couleur, self.coche, self.cmd = texte, rond, largeur, hauteur, couleur, False, commande
        self.bind("<ButtonRelease-1>", lambda e: commande and commande(self))
        self.dessiner()

    def mettre(self, v):
        self.coche = v
        self.dessiner()

    def dessiner(self):
        self.delete("all")
        y = self.h // 2
        if self.rond:
            self.create_oval(2, y - 11, 24, y + 11, outline=CYAN if self.coche else DISCRET, width=2)
            if self.coche:
                self.create_oval(8, y - 5, 18, y + 5, fill=CYAN, outline="")
        else:
            rr(self, 2, y - 11, 24, y + 11, 6, fill=AMBRE if self.coche else FOND, outline=AMBRE if self.coche else DISCRET, width=2)
            if self.coche:
                self.create_line(7, y, 12, y + 5, 19, y - 5, fill="#1a1a1a", width=3)
        self.create_text(36, y, text=self.texte, anchor="w", font=(POLICE, 12), fill=self.couleur, width=self.l - 40)
