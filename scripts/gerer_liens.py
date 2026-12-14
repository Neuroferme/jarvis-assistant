# -*- coding: utf-8 -*-
"""Petite fenetre pour gerer ses liens : musique (playlist), streaming, et tout ce qu'on veut ajouter.
Un lien par ligne :  nom = adresse      (ex.  streaming = https://www.netflix.com)
Ensuite on dit : « ouvre le streaming » ou « mets de la musique »."""
import base64, json, os, re, sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHIER = os.path.join(RACINE, "reglages_assistant.json")

def lire():
    try:
        with open(FICHIER, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def liens_vers_texte(liens):
    return "\n".join("%s = %s" % (k, v) for k, v in liens.items())

def texte_vers_liens(txt):
    liens = {}
    for l in (txt or "").splitlines():
        m = re.match(r"\s*([^=\s][^=]*?)\s*(?:=|\s)\s*(https?://\S+|www\.\S+)\s*$", l.strip())
        if m:
            url = m.group(2)
            liens[m.group(1).strip().lower()] = url if url.startswith("http") else "https://" + url
    return liens

def liens_actuels(d):
    if isinstance(d.get("liens"), dict):
        return d["liens"]
    try:    # reglages sans liens : on propose la playlist d'origine pour ne pas la perdre
        t = open(os.path.join(RACINE, "scripts", "discussion_fluide.py"), encoding="utf-8").read()
        m = re.search(r'PLAYLIST_B64 = "([^"]+)"', t)
        return {"musique": base64.b64decode(m.group(1)).decode()} if m else {}
    except Exception:
        return {}

def enregistrer(txt):
    d = lire()
    d["liens"] = texte_vers_liens(txt)
    with open(FICHIER, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return d["liens"]

def main():
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.title("Mes liens")
    root.geometry("620x420")
    root.configure(bg="#0b1220")
    tk.Label(root, text="Mes liens", bg="#0b1220", fg="#3aa0ff", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=20, pady=(16, 0))
    tk.Label(root, text="Un lien par ligne :  nom = adresse.   « musique » est ta playlist.\nExemple :  streaming = https://www.netflix.com\nEnsuite dis : « ouvre le streaming ».",
             bg="#0b1220", fg="#e6edf7", font=("Segoe UI", 10), justify="left").pack(anchor="w", padx=20, pady=8)
    t = tk.Text(root, height=10, bg="#16213a", fg="#e6edf7", insertbackground="#e6edf7", font=("Consolas", 10), relief="flat")
    t.pack(fill="both", expand=True, padx=20)
    t.insert("1.0", liens_vers_texte(liens_actuels(lire())))
    def ok():
        n = enregistrer(t.get("1.0", "end"))
        messagebox.showinfo("Enregistré", "%d lien(s) enregistré(s).\nRedémarre l'assistant pour qu'il les prenne en compte." % len(n))
        root.destroy()
    tk.Button(root, text="Enregistrer", command=ok, bg="#3aa0ff", fg="white", font=("Segoe UI", 12, "bold"), relief="flat").pack(pady=14, ipadx=20, ipady=4)
    root.mainloop()

if __name__ == "__main__":
    main()
