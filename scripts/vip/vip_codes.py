# -*- coding: utf-8 -*-
"""Gestion locale des personnes VIP et de leurs codes (sur le PC du concepteur uniquement).
Les codes en clair restent dans un fichier local privé ; le service en ligne ne recevra que leur empreinte (hash)."""
import json, os, secrets, hashlib, time

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O/1/I pour éviter les confusions


def nouveau_code():
    s = "".join(secrets.choice(ALPHABET) for _ in range(25))
    return "-".join(s[i:i + 5] for i in range(0, 25, 5))


def empreinte(code):
    propre = "".join(c for c in code.upper() if c.isalnum())
    return hashlib.sha256(("jarvis-vip|" + propre).encode()).hexdigest()


class Base:
    """personnes: [{id, nom, type('vip'|'oui'|'non'|'ancien'), pcs:[{code, etat('libre'|'verrouille'|'bloque'), pc_nom}]}]"""

    def __init__(self, chemin):
        self.chemin = chemin
        self.d = {"suivant": 1, "personnes": []}
        if os.path.exists(chemin):
            try:
                self.d = json.load(open(chemin, encoding="utf-8"))
            except Exception:
                pass

    def sauver(self):
        tmp = self.chemin + ".tmp"
        json.dump(self.d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, self.chemin)

    @property
    def personnes(self):
        return self.d["personnes"]

    def _p(self, pid):
        return next(p for p in self.personnes if p["id"] == pid)

    def ajouter_personne(self, nom, type_="vip"):
        p = {"id": self.d["suivant"], "nom": nom.strip(), "type": type_, "pcs": []}
        self.d["suivant"] += 1
        self.personnes.append(p)
        if type_ == "vip":
            p["pcs"].append({"code": nouveau_code(), "etat": "libre", "pc_nom": ""})
        self.sauver()
        return p

    def ajouter_pc(self, pid):
        p = self._p(pid)
        c = {"code": nouveau_code(), "etat": "libre", "pc_nom": ""}
        p["pcs"].append(c)
        self.sauver()
        return c

    def changer_code(self, pid, code):
        for c in self._p(pid)["pcs"]:
            if c["code"] == code:
                c["code"], c["etat"], c["pc_nom"] = nouveau_code(), "libre", ""
                self.sauver()
                return c["code"]

    def retirer(self, pid):
        self.d["personnes"] = [p for p in self.personnes if p["id"] != pid]
        self.sauver()

    def debloquer(self, pid, code):
        for c in self._p(pid)["pcs"]:
            if c["code"] == code and c["etat"] == "bloque":
                c["etat"] = "verrouille" if c.get("pc_nom") else "libre"
        self.sauver()
