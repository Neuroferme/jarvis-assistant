import os, re, sys, time, asyncio, tempfile, winsound, tkinter as tk

MOTS_NOMBRES = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5,
    "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11,
    "douze": 12, "quinze": 15, "vingt": 20, "trente": 30, "quarante": 40,
    "quarante-cinq": 45, "cinquante": 50, "soixante": 60
}

def extraire_duree_minuteur(demande):
    d = demande.lower().strip(" .!?,")
    m_mix = re.search(r"\b1\s*min(?:ute)?s?[,\s]+(\d+)\s*sec(?:onde)?s?\b", d)
    if m_mix:
        s = int(m_mix.group(1))
        return s, f"{s} seconde" + ("s" if s > 1 else "")

    est_seconde = "sec" in d
    m = re.search(r"\b(\d+)\b", d)
    if m:
        val = int(m.group(1))
    else:
        val = 1
        for mot, num in sorted(MOTS_NOMBRES.items(), key=lambda x: -len(x[0])):
            if re.search(rf"\b{re.escape(mot)}\b", d):
                val = num
                break
    unite = "seconde" if est_seconde else "minute"
    if val > 1:
        unite += "s"
    total_sec = val if est_seconde else val * 60
    return total_sec, f"{val} {unite}"

def _parler_fin_minuteur(texte):
    try:
        import edge_tts, pygame
        mp3 = os.path.join(tempfile.gettempdir(), f"fin_min_{int(time.time())}.mp3")
        async def _gen():
            await edge_tts.Communicate(texte, "fr-FR-HenriNeural", rate="-5%", pitch="-5Hz").save(mp3)
        asyncio.run(_gen())
        pygame.mixer.init()
        pygame.mixer.music.load(mp3)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.1)
        pygame.mixer.quit()
        os.remove(mp3)
    except Exception:
        for _ in range(3):
            winsound.Beep(1000, 220)

def lancer_fenetre_minuteur(total_sec, libelle):
    root = tk.Tk()
    root.title(f"Minuteur Jarvis - {libelle}")
    root.geometry("270x115+1620+40")
    root.configure(bg="#0d1117")
    root.attributes("-topmost", True)
    root.resizable(False, False)

    lbl_titre = tk.Label(root, text=f"MINUTEUR ({libelle.upper()})", fg="#58a6ff", bg="#0d1117", font=("Segoe UI", 9, "bold"))
    lbl_titre.pack(pady=(10, 2))

    lbl_temps = tk.Label(root, text="00:00", fg="#ffffff", bg="#0d1117", font=("Consolas", 26, "bold"))
    lbl_temps.pack()

    tk.Button(root, text="Fermer", command=root.destroy, bg="#21262d", fg="#c9d1d9", bd=0, padx=10, pady=2, font=("Segoe UI", 8)).pack(pady=(2, 6))

    fin = time.time() + total_sec

    def maj():
        restant = int(round(fin - time.time()))
        if restant > 0:
            mins, secs = divmod(restant, 60)
            heures, mins = divmod(mins, 60)
            lbl_temps.config(text=f"{heures:02d}:{mins:02d}:{secs:02d}" if heures else f"{mins:02d}:{secs:02d}")
            root.after(250, maj)
        else:
            lbl_temps.config(text="00:00", fg="#3fb950")
            lbl_titre.config(text="TERMIN? !", fg="#3fb950")
            root.update()
            _parler_fin_minuteur(f"Virus, ton minuteur de {libelle} est termin? !")
            root.after(2000, root.destroy)

    maj()
    root.mainloop()

if __name__ == "__main__":
    sec = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    lib = sys.argv[2] if len(sys.argv) > 2 else "1 minute"
    lancer_fenetre_minuteur(sec, lib)
