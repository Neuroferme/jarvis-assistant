import re, comtypes
from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

APPS_AUDIO = {
    "chrome": "chrome.exe",
    "cr\u00f4me": "chrome.exe",
    "crome": "chrome.exe",
    "firefox": "firefox.exe",
    "edge": "msedge.exe",
    "vlc": "vlc.exe",
    "spotify": "spotify.exe",
    "discord": "discord.exe",
    "youtube": "chrome.exe"
}

def regler_volume_application(demande, parler):
    comtypes.CoInitialize()
    try:
        d = demande.lower()
        baisser = any(m in d for m in ("baisse", "diminue", "r\u00e9duis", "reduis", "moins fort"))
        monter = any(m in d for m in ("monte", "augmente", "plus fort"))
        couper = any(m in d for m in ("coupe", "muet", "mute", "silence"))
        remettre = any(m in d for m in ("remets", "active", "unmute"))

        cible_exe = None
        nom_affiche = "Chrome"
        for mot, exe in APPS_AUDIO.items():
            if mot in d:
                cible_exe = exe
                nom_affiche = "Chrome" if "chrome" in exe else mot.capitalize()
                break

        if not cible_exe:
            return

        m_pct = re.search(r"(?:\u00e0|a)?\s*(\d{1,3})\s*(?:%|pour\s*cent|pourcent)", d)
        pct_cible = min(100, max(0, int(m_pct.group(1)))) / 100.0 if m_pct else None

        sessions_app = []
        for session in AudioUtilities.GetAllSessions():
            try:
                if session.Process and session.Process.name().lower() == cible_exe:
                    sessions_app.append(session)
            except Exception:
                pass

        if not sessions_app:
            parler(f"Je ne d\u00e9tecte aucun son actif dans {nom_affiche}, Virus.")
            return

        actives = [s for s in sessions_app if getattr(s, "State", 0) == 1]
        ref = actives[0] if actives else sessions_app[0]
        actuel = ref._ctl.QueryInterface(ISimpleAudioVolume).GetMasterVolume()

        if couper:
            for s in sessions_app:
                s._ctl.QueryInterface(ISimpleAudioVolume).SetMute(1, None)
            parler(f"Son de {nom_affiche} coup\u00e9, Virus.")
            return

        if remettre:
            for s in sessions_app:
                s._ctl.QueryInterface(ISimpleAudioVolume).SetMute(0, None)
            parler(f"Son de {nom_affiche} r\u00e9tabli, Virus.")
            return

        if pct_cible is not None:
            nouveau = pct_cible
        elif baisser:
            nouveau = round(max(0.05, actuel - 0.20), 2)
        elif monter:
            nouveau = round(min(1.0, actuel + 0.20), 2)
        else:
            nouveau = actuel

        for s in sessions_app:
            vol = s._ctl.QueryInterface(ISimpleAudioVolume)
            vol.SetMute(0, None)
            vol.SetMasterVolume(nouveau, None)

        parler(f"Volume de {nom_affiche} r\u00e9gl\u00e9 \u00e0 {int(round(nouveau * 100))} pour cent, Virus.")
    finally:
        comtypes.CoUninitialize()