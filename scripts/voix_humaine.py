import os, wave, urllib.request

DOSSIER_VOIX = r"{{INSTALL}}\voix_piper"
os.makedirs(DOSSIER_VOIX, exist_ok=True)
MODELE_ONNX = os.path.join(DOSSIER_VOIX, "fr_FR-tom-medium.onnx")
MODELE_JSON = os.path.join(DOSSIER_VOIX, "fr_FR-tom-medium.onnx.json")

_voice = None

def _preparer_voix():
    global _voice
    if _voice is not None:
        return _voice
    base_url = "https://huggingface.co"
    if not os.path.exists(MODELE_ONNX):
        urllib.request.urlretrieve(f"{base_url}/fr_FR-tom-medium.onnx", MODELE_ONNX)
    if not os.path.exists(MODELE_JSON):
        urllib.request.urlretrieve(f"{base_url}/fr_FR-tom-medium.onnx.json", MODELE_JSON)
    from piper.voice import PiperVoice
    _voice = PiperVoice.load(MODELE_ONNX)
    return _voice

def generer_audio_humain(texte, chemin_wav):
    try:
        v = _preparer_voix()
        with wave.open(chemin_wav, "wb") as wav_file:
            v.synthesize(texte, wav_file)
        return os.path.exists(chemin_wav) and os.path.getsize(chemin_wav) > 100
    except Exception:
        return False
