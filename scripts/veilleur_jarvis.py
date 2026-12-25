# -*- coding: utf-8 -*-
"""Veilleur : quand l'assistant est eteint, il ecoute UNE seule phrase ("<nom>, allume-toi") et relance l'assistant.
Il ne garde rien, n'envoie rien, et rend le micro des que l'assistant tourne. Lance en silence (pythonw) par l'assistant."""
import os, re, sys, time, json, glob, socket, threading, subprocess, unicodedata, difflib

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)                      # dossier d'installation (celui qui contient scripts\)
JOURNAL = os.path.join(RACINE, "veilleur_log.txt")
PORT_UNIQUE = 47613
FS, BLOC = 16000, 512
DATE_FICHIER = os.path.getmtime(os.path.abspath(__file__))


def log(*a):
    try:
        if os.path.exists(JOURNAL) and os.path.getsize(JOURNAL) > 100000:
            os.remove(JOURNAL)
        with open(JOURNAL, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), " ".join(str(x) for x in a)))
    except Exception:
        pass


def _sans_accents(t):
    t = unicodedata.normalize("NFD", (t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9' ]+", " ", t.replace("-", " ").replace("'", " "))


def _noms():
    noms = ["jarvis"]
    try:
        with open(os.path.join(RACINE, "reglages_assistant.json"), encoding="utf-8-sig") as f:
            r = json.load(f)
        noms = [r.get("nom_assistant") or "jarvis"] + list(r.get("variantes_nom") or [])
    except Exception:
        pass
    return [n for n in (_sans_accents(x).strip() for x in noms) if n]


def _proche(mot, cible, seuil=0.72):
    return mot == cible or difflib.SequenceMatcher(None, mot, cible).ratio() >= seuil


def est_une_demande_de_reveil(texte, noms):
    """Vrai pour 'Jarvis, allume-toi' meme mal ecrit par la reconnaissance ("J'envis, allume-toi", "J'arrive a l'ime-toi").
    Phrase courte seulement."""
    mots = _sans_accents(texte).split()
    if not mots or len(mots) > 7:
        return False
    debuts = [mots[0], "".join(mots[:2]), "".join(mots[:3])]
    a_nom = (any(_proche(m, n) for m in mots for n in noms) or any(n in " ".join(mots) for n in noms)
             or any(len(n) >= 4 and difflib.SequenceMatcher(None, d, n).ratio() >= 0.6 for d in debuts for n in noms))
    verbe = (any(_proche(m, v, 0.75) for m in mots for v in ("allume", "allumes", "rallume", "reveille", "demarre", "reveil", "allumer"))
             or (any(m in ("toi", "toit", "tois", "toie", "thoi") for m in mots) and any(re.search(r"(lum|ume|ime|eme|veil|demar)", m) for m in mots)))
    return bool(a_nom and verbe)


def _lanceur():
    try:
        with open(os.path.join(RACINE, "lanceur_jarvis.txt"), encoding="utf-8-sig") as f:
            p = f.read().strip()
        if os.path.isfile(p):
            return p
    except Exception:
        pass
    for p in glob.glob(os.path.join(RACINE, "Lancer_*.bat")):
        return p
    return ""


def _jarvis_tourne():
    try:
        import psutil
        for p in psutil.process_iter(["name", "cmdline"]):
            if (p.info.get("name") or "").lower() in ("python.exe", "pythonw.exe") and "discussion_fluide" in " ".join(p.info.get("cmdline") or []):
                return True
        return False
    except ImportError:
        pass
    except Exception:
        return True
    try:
        cmd = ("@(Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'python.exe' -or $_.Name -eq 'pythonw.exe') -and "
               "$_.CommandLine -like '*discussion_fluide*' }).Count")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, creationflags=0x08000000, timeout=25)
        return (r.stdout or "").strip() not in ("", "0")
    except Exception:
        return True            # dans le doute on laisse le micro a l'assistant


_etat = {"tourne": True, "fin": False}


def _surveiller():
    while not _etat["fin"]:
        try:
            _etat["tourne"] = _jarvis_tourne()
        except Exception:
            _etat["tourne"] = True
        time.sleep(4)


def _micro():
    """Meme micro que l'assistant (il note son nom dans micro_jarvis.txt), sinon le micro par defaut."""
    try:
        import sounddevice as sd
        with open(os.path.join(RACINE, "micro_jarvis.txt"), encoding="utf-8-sig") as f:
            nom = f.read().strip()
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] >= 1 and d["name"] == nom:
                return i
    except Exception:
        pass
    return None


def _decoupe_phrases(flux_blocs, seuil_min=0.010):
    """Generateur : recoit des blocs audio (numpy float32) et renvoie une phrase (liste de blocs) quand la voix s'arrete."""
    import numpy as np
    fond, buf, en, sil, duree = 0.0, [], False, 0, 0
    pre = []
    for data in flux_blocs:
        niv = float(np.sqrt(np.mean(np.square(data))))
        if not en:
            fond = niv if fond == 0.0 else fond * 0.98 + niv * 0.02
        seuil = max(seuil_min, fond * 3.0)
        if niv > seuil:
            if not en:
                en, buf, sil, duree = True, list(pre), 0, 0
            sil = 0
        elif en:
            sil += 1
        if en:
            buf.append(data)
            duree += 1
            if sil > 20 or duree > 130:               # ~0,65 s de silence, ou 4 s au maximum
                if duree - sil >= 10:                  # au moins ~0,3 s de voix
                    yield buf
                en, buf, sil, duree = False, [], 0, 0
        else:
            pre.append(data)
            if len(pre) > 8:
                pre.pop(0)


def _flux(stream):
    while _etat["tourne"] is False and not _etat["fin"]:
        data, _ = stream.read(BLOC)
        yield data[:, 0] if data.ndim > 1 else data


def _voix_ok(audio):
    """Seule la voix enregistree de Virus peut rallumer Jarvis. En cas de doute ou d'erreur technique : on laisse passer (jamais bloque dehors)."""
    try:
        sys.path.insert(0, os.path.join(ICI, "orchestre_dev"))
        import voix, visage
        if not (voix.enregistre() and voix.modele_present()):
            return True
        sc = voix.score(audio)
        if sc is None:
            return True
        seuil = float(visage._config().get("seuil_voix", voix.SEUIL_VOIX_DEFAUT))
        if sc < seuil:
            log("Reveil refuse : ce n'est pas la voix enregistree (ressemblance %.2f, seuil %.2f)" % (sc, seuil))
            return False
        log("Voix reconnue (ressemblance %.2f)" % sc)
        return True
    except Exception as e:
        log("Controle de voix ignore :", repr(e))
        return True


def _allumer():
    p = _lanceur()
    if not p:
        log("Impossible : lanceur de l'assistant introuvable (lanceur_jarvis.txt)")
        return False
    try:
        import winsound
        winsound.Beep(880, 140)
    except Exception:
        pass
    log("Reveil entendu : je lance", p)
    try:
        subprocess.Popen('cmd /c start "Jarvis" cmd /c ""%s""' % p, cwd=os.path.dirname(p), creationflags=0x08000000)
        return True
    except Exception as e:
        log("Lancement impossible :", e)
        return False


def main():
    verrou = socket.socket()
    try:
        verrou.bind(("127.0.0.1", PORT_UNIQUE))
    except OSError:
        return                                          # un veilleur tourne deja
    log("=== Veilleur demarre ===")
    threading.Thread(target=_surveiller, daemon=True).start()
    noms = _noms()
    modele = None
    pas_avant = 0.0
    while True:
        try:
            if os.path.getmtime(__file__) != DATE_FICHIER:      # le programme a ete mis a jour : je me relance
                log("Mise a jour detectee : je me relance")
                verrou.close()
                subprocess.Popen([sys.executable, os.path.abspath(__file__)], creationflags=0x08000000)
                return
            if _etat["tourne"] or time.time() < pas_avant:
                time.sleep(2)
                continue
            import numpy as np
            import sounddevice as sd
            with sd.InputStream(samplerate=FS, channels=1, dtype="float32", blocksize=BLOC, device=_micro()) as stream:
                log("Je veille : dis '%s, allume-toi'" % noms[0])
                for phrase in _decoupe_phrases(_flux(stream)):
                    if modele is None:
                        from faster_whisper import WhisperModel
                        modele = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=2)
                    audio = np.concatenate(phrase).astype("float32")
                    # Plus d'indice "Jarvis, reveille-toi" : sans voix claire, la reconnaissance le recopiait et rallumait Jarvis a tort.
                    # On ecarte aussi les passages sans voix (VAD) ou peu surs.
                    segs, _ = modele.transcribe(audio, language="fr", beam_size=1, vad_filter=True,
                                                vad_parameters={"min_silence_duration_ms": 300},
                                                condition_on_previous_text=False, no_speech_threshold=0.5)
                    texte = " ".join(s.text for s in segs
                                     if getattr(s, "no_speech_prob", 0.0) < 0.6 and getattr(s, "avg_logprob", 0.0) > -1.2).strip()
                    if texte:
                        log("Entendu :", texte)
                    if est_une_demande_de_reveil(texte, noms):
                        if not _voix_ok(audio):
                            continue
                        if _allumer():
                            pas_avant = time.time() + 90
                        break
        except Exception as e:
            log("Erreur :", repr(e))
            time.sleep(5)


if __name__ == "__main__":
    main()
