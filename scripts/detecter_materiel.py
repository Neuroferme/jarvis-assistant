# -*- coding: utf-8 -*-
"""Detection automatique du materiel du PC et choix d'un profil adapte (modele d'IA, reglages LM Studio, avatar).
Ecrit profil_materiel.json a cote du dossier scripts. Ne modifie RIEN d'autre sur le PC."""
import json, os, re, subprocess, sys

def _cmd(args, delai=15):
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=delai, creationflags=0x08000000 if os.name == "nt" else 0)
        return (r.stdout or "").strip()
    except Exception:
        return ""

def _ps(script):
    return _cmd(["powershell", "-NoProfile", "-Command", script], 25)

def ram_go():
    if os.name == "nt":
        t = _ps("(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory")
        if t.strip().isdigit():
            return round(int(t.strip()) / 1024 ** 3, 1)
    try:
        import psutil
        return round(psutil.virtual_memory().total / 1024 ** 3, 1)
    except Exception:
        return 0.0

def cpu_nom():
    if os.name == "nt":
        return _ps("(Get-CimInstance Win32_Processor | Select-Object -First 1).Name").strip()
    return ""

def cartes_graphiques():
    """Liste de {nom, fabricant, vram_go}. NVIDIA : nvidia-smi (fiable). Autres : registre (AdapterRAM est limite a 4 Go)."""
    cartes = []
    smi = _cmd(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    for l in smi.splitlines():
        p = [x.strip() for x in l.split(",")]
        if len(p) == 2 and p[1].isdigit():
            cartes.append({"nom": p[0], "fabricant": "NVIDIA", "vram_go": round(int(p[1]) / 1024, 1)})
    if cartes:
        return cartes
    if os.name == "nt":
        noms = [n.strip() for n in _ps("(Get-CimInstance Win32_VideoController).Name").splitlines() if n.strip()]
        reg = _ps("Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' "
                  "-ErrorAction SilentlyContinue | ForEach-Object { $_.DriverDesc + '|' + $_.'HardwareInformation.qwMemorySize' }")
        vram = {}
        for l in reg.splitlines():
            if "|" in l:
                n, v = l.split("|", 1)
                if v.strip().isdigit():
                    vram[n.strip()] = round(int(v.strip()) / 1024 ** 3, 1)
        adapt = _ps("(Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '|' + $_.AdapterRAM })")
        petit = {}
        for l in adapt.splitlines():
            if "|" in l:
                n, v = l.split("|", 1)
                if v.strip().isdigit():
                    petit[n.strip()] = round(int(v.strip()) / 1024 ** 3, 1)
        for n in noms:
            fab = "NVIDIA" if re.search(r"nvidia|geforce|rtx|gtx", n, re.I) else "AMD" if re.search(r"amd|radeon|\brx\b", n, re.I) \
                else "Intel" if re.search(r"intel|uhd|iris|arc", n, re.I) else "inconnu"
            cartes.append({"nom": n, "fabricant": fab, "vram_go": vram.get(n) or petit.get(n) or 0.0})
    return cartes

def choisir_profil(ram, cartes):
    """Retourne le profil conseille. Regles simples et prudentes : mieux vaut un assistant un peu plus petit mais fluide."""
    # la meilleure carte : on prefere NVIDIA (CUDA), puis la plus grosse memoire video ; les cartes integrees comptent peu
    dedie = [c for c in cartes if not (c["fabricant"] == "Intel" and not re.search(r"arc", c["nom"], re.I))]
    dedie.sort(key=lambda c: (c["fabricant"] == "NVIDIA", c["vram_go"]), reverse=True)
    g = dedie[0] if dedie else None
    vram = g["vram_go"] if g else 0.0
    fab = g["fabricant"] if g else "aucune"
    if g and fab == "NVIDIA":
        moteur = "cuda"
    elif g and fab in ("AMD", "Intel") and vram >= 4:
        moteur = "vulkan"
    else:
        moteur, vram = "cpu", 0.0
    if moteur != "cpu" and vram >= 12:
        niveau, chat, ctx = "confortable", "qwen3.5-9b", 8192
    elif moteur != "cpu" and vram >= 6:
        niveau, chat, ctx = "moyen", "qwen3.5-4b", 8192
    elif moteur != "cpu" and vram >= 4:
        niveau, chat, ctx = "leger", "qwen3.5-2b", 4096
    else:
        niveau, chat, ctx = "tres leger (processeur seul)", "qwen3.5-2b", 4096
    if ram and ram < 12:
        niveau, chat, ctx = "tres leger (peu de memoire)", "qwen3.5-2b", 2048
    coder_ok = moteur != "cpu" and vram >= 6 and (ram == 0 or ram >= 16)
    return {
        "niveau": niveau,
        "moteur_ia": moteur,                       # cuda (NVIDIA) / vulkan (AMD, Intel Arc) / cpu
        "modele_discussion": chat,
        "taille_contexte": ctx,
        "gpu_offload": "max" if moteur != "cpu" else "0",
        "modele_code": "qwen2.5-coder-7b-instruct" if coder_ok else None,   # sinon : relecture en ligne seulement
        "code_charge_a_la_demande": True,          # le modele de code est charge seulement quand on demande un programme
        "avatar_anime": bool(moteur == "cuda" and vram >= 8 and ram >= 16),
        "remarque": ("Carte %s %s Go" % (g["nom"], vram) if g else "Pas de carte graphique utilisable : tout tourne sur le processeur (plus lent).")
    }

def main():
    ram = ram_go()
    cartes = cartes_graphiques()
    res = {"ram_go": ram, "processeur": cpu_nom(), "cartes": cartes, "profil": choisir_profil(ram, cartes)}
    sortie = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profil_materiel.json")
    try:
        with open(sortie, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("Ecriture impossible :", e)
    p = res["profil"]
    print("RAM : %s Go | Processeur : %s" % (ram, res["processeur"] or "?"))
    for c in cartes:
        print("Carte : %s (%s) %s Go" % (c["nom"], c["fabricant"], c["vram_go"]))
    print("PROFIL CONSEILLE : %s | moteur %s | modele %s | code %s | avatar onde : oui | avatar visage (carte NVIDIA) : %s" % (
        p["niveau"], p["moteur_ia"], p["modele_discussion"], p["modele_code"] or "en ligne seulement", "oui" if p["avatar_anime"] else "non"))
    return res

if __name__ == "__main__":
    main()
