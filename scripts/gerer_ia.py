# -*- coding: utf-8 -*-
"""Fenetre pour ajouter des IA en ligne (ChatGPT, Copilot, Claude, Perplexity...) a cote de Gemini et Mistral.
Une IA par ligne :  nom = adresse.  Puis « Connecter » : une fenetre Chrome s'ouvre, tu te connectes avec TON compte
(gratuit ou abonnement), tu la fermes. L'assistant s'en sert ensuite pour faire relire ses programmes.
Attention : certains sites bloquent les navigateurs pilotes par un programme. Si une IA ne repond pas, l'assistant passe a la suivante."""
import json, os, re, subprocess, sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHIER = os.path.join(RACINE, "reglages_assistant.json")
PRESETS = {"ChatGPT": "https://chatgpt.com/", "Copilot": "https://copilot.microsoft.com/",
           "Claude": "https://claude.ai/new", "Perplexity": "https://www.perplexity.ai/"}

def lire():
    try:
        with open(FICHIER, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def vers_texte(liste):
    return "\n".join("%s = %s" % (e.get("nom", ""), e.get("url", "")) for e in liste)

def vers_liste(txt):
    res = []
    for l in (txt or "").splitlines():
        m = re.match(r"\s*([^=\s][^=]*?)\s*(?:=|\s)\s*(https?://\S+|www\.\S+)\s*$", l.strip())
        if m:
            url = m.group(2)
            res.append({"nom": m.group(1).strip(), "url": url if url.startswith("http") else "https://" + url})
    return res

def enregistrer(txt):
    d = lire()
    d["ia_en_ligne"] = vers_liste(txt)
    with open(FICHIER, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return d["ia_en_ligne"]

def dossier_profil(nom):
    return os.path.join(RACINE, "profil_" + (re.sub(r"[^a-z0-9]+", "", nom.lower()) or "ia"))

def chrome():
    for v in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        p = os.path.join(os.environ.get(v, ""), "Google", "Chrome", "Application", "chrome.exe")
        if os.path.isfile(p):
            return p
    return None

def connecter(nom, url):
    c = chrome()
    if not c:
        return False
    os.makedirs(dossier_profil(nom), exist_ok=True)
    subprocess.Popen([c, "--user-data-dir=" + dossier_profil(nom), "--disable-sync", "--disable-extensions",
                      "--no-first-run", "--no-default-browser-check", url])
    return True

def main():
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.title("Mes IA en ligne")
    root.geometry("660x560")
    root.configure(bg="#0b1220")
    tk.Label(root, text="Mes IA en ligne", bg="#0b1220", fg="#3aa0ff", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=20, pady=(16, 0))
    tk.Label(root, text="Gemini est l'IA principale et Mistral la seconde, au cas où (leurs propres boutons de connexion).\nIci, ajoute d'autres IA (compte gratuit ou abonnement) : elles passent en dernier, et certaines peuvent refuser.\n"
                        "Une IA par ligne :  nom = adresse.  Clique sur Enregistrer, puis sur Connecter à côté de l'IA.\n"
                        "Certains sites bloquent les navigateurs pilotés par un programme : si l'un ne répond pas, l'assistant passe au suivant.",
             bg="#0b1220", fg="#e6edf7", font=("Segoe UI", 10), justify="left", wraplength=620).pack(anchor="w", padx=20, pady=8)
    t = tk.Text(root, height=7, bg="#16213a", fg="#e6edf7", insertbackground="#e6edf7", font=("Consolas", 10), relief="flat")
    t.pack(fill="x", padx=20)
    t.insert("1.0", vers_texte(lire().get("ia_en_ligne") or []))
    fp = tk.Frame(root, bg="#0b1220")
    fp.pack(anchor="w", padx=20, pady=6)
    tk.Label(fp, text="Ajouter :", bg="#0b1220", fg="#9fb0c8").pack(side="left")
    def ajoute(n):
        cur = t.get("1.0", "end").strip()
        if n.lower() not in cur.lower():
            t.insert("end", ("\n" if cur else "") + "%s = %s\n" % (n, PRESETS[n]))
    for n in PRESETS:
        tk.Button(fp, text=n, command=lambda n=n: ajoute(n), bg="#1d2c4a", fg="white", relief="flat").pack(side="left", padx=4)
    fc = tk.Frame(root, bg="#0b1220")
    fc.pack(fill="x", padx=20, pady=6)
    def rafraichir():
        for w in fc.winfo_children():
            w.destroy()
        for e in lire().get("ia_en_ligne") or []:
            etat = "connectée" if os.path.isdir(dossier_profil(e["nom"])) else "pas encore connectée"
            tk.Button(fc, text="Connecter %s (%s)" % (e["nom"], etat), bg="#3aa0ff", fg="white", relief="flat",
                      command=lambda e=e: connecter(e["nom"], e["url"]) or messagebox.showwarning("Chrome introuvable", "Installe Google Chrome d'abord.")).pack(anchor="w", pady=2, ipadx=8)
    def ok():
        n = enregistrer(t.get("1.0", "end"))
        rafraichir()
        messagebox.showinfo("Enregistré", "%d IA enregistrée(s).\nClique sur « Connecter » pour chacune, connecte-toi, puis ferme la fenêtre Chrome.\nRedémarre ensuite l'assistant." % len(n))
    tk.Button(root, text="Enregistrer", command=ok, bg="#3aa0ff", fg="white", font=("Segoe UI", 12, "bold"), relief="flat").pack(pady=8, ipadx=20, ipady=4)
    rafraichir()
    root.mainloop()

if __name__ == "__main__":
    main()
