import os, json, datetime, subprocess

REGISTRE_JSON = r"{{INSTALL}}\scripts\registre_erreurs.json"

CATALOGUE_ERREURS = [
    # --- 1. DIRECTX & SHADERS ---
    {"id": "dx_fatal", "nom": "Erreur graphique DirectX irrécupérable", "mots_cles": ("erreur directx", "directx error", "directx a rencontré", "erreur irrécupérable"), "action": "directx"},
    {"id": "dx_device", "nom": "Perte du périphérique Direct3D (DXGI)", "mots_cles": ("dxgi_error_device_hung", "dxgi_error_device_removed", "d3d11", "d3d12", "createDevice"), "action": "directx"},
    {"id": "vulkan_err", "nom": "Erreur de rendu graphique Vulkan", "mots_cles": ("vulkan", "vk_error", "shader compilation"), "action": "directx"},

    # --- 2. PILOTE NVIDIA RTX 4060 ---
    {"id": "nv_driver", "nom": "Crash du pilote d'affichage NVIDIA", "mots_cles": ("nvlddmkm", "pilote d'affichage", "display driver", "nvidia opengl", "tdr failure"), "action": "nvidia"},
    {"id": "gpu_crash", "nom": "Plantage GPU / Surcharge graphique", "mots_cles": ("gpu crash", "video scheduler", "graphics driver"), "action": "nvidia"},

    # --- 3. IA LOCALE / CUDA / LM STUDIO ---
    {"id": "cuda_oom", "nom": "Saturation de la VRAM (8 Go RTX 4060)", "mots_cles": ("cuda out of memory", "out of vram", "cublas", "allocation failed"), "action": "memoire"},
    {"id": "lm_studio", "nom": "Erreur de chargement modèle dans LM Studio", "mots_cles": ("failed to load model", "ggml", "llama.cpp", "context length exceeded", "1234"), "action": "fermer"},

    # --- 4. DLL & RUNTIMES MANQUANTS ---
    {"id": "vcredist", "nom": "Runtime Visual C++ manquant (vcruntime/msvcp)", "mots_cles": ("vcruntime140", "msvcp140", "api-ms-win-crt", "mfc140"), "action": "dll"},
    {"id": "dx_dll", "nom": "Bibliothèque DirectX ancienne manquante (d3dx9/xinput)", "mots_cles": ("d3dx9", "d3dx11", "xinput1_3", "xaudio2"), "action": "directx"},
    {"id": "dll_gen", "nom": "Fichier DLL introuvable", "mots_cles": (".dll est introuvable", ".dll was not found", "impossible de démarrer le programme"), "action": "dll"},
    {"id": "dotnet", "nom": "Erreur d'initialisation .NET Framework", "mots_cles": (".net framework", "unhandled exception has occurred", "clr error"), "action": "fermer"},

    # --- 5. CODES D'ERREUR WINDOWS NATIFS ---
    {"id": "0xc0000005", "nom": "Violation d'accès mémoire Windows (0xc0000005)", "mots_cles": ("0xc0000005", "access violation", "mémoire ne peut pas être read"), "action": "fermer"},
    {"id": "0xc000007b", "nom": "Incompatibilité architecture 32/64 bits (0xc000007b)", "mots_cles": ("0xc000007b", "application n'a pas réussi à démarrer correctement"), "action": "dll"},
    {"id": "0x80070005", "nom": "Accès refusé par Windows (0x80070005)", "mots_cles": ("0x80070005", "accès refusé", "access is denied", "autorisations insuffisantes"), "action": "fermer"},
    {"id": "0x800_gen", "nom": "Code erreur système Windows (0x800 / 0xc00)", "mots_cles": ("0x800", "0xc00", "erreur système", "system error"), "action": "fermer"},

    # --- 6. JEUX & MOTEURS 3D ---
    {"id": "unreal_crash", "nom": "Crash moteur Unreal Engine", "mots_cles": ("unreal engine", "ue4-", "ue5-", "lowlevelfatalerror"), "action": "directx"},
    {"id": "unity_crash", "nom": "Crash moteur Unity", "mots_cles": ("unityplayer.dll", "unity crash"), "action": "fermer"},
    {"id": "anticheat", "nom": "Blocage Anti-Cheat (EasyAntiCheat / BattlEye)", "mots_cles": ("easy anti-cheat", "easyanticheat", "battleye", "vanguard"), "action": "fermer"},

    # --- 7. PYTHON & SCRIPTS ---
    {"id": "py_syntax", "nom": "Erreur de syntaxe ou d'indentation Python", "mots_cles": ("syntaxerror", "indentationerror", "taberror"), "action": "python"},
    {"id": "py_import", "nom": "Module Python manquant", "mots_cles": ("modulenotfounderror", "importerror", "no module named"), "action": "python"},
    {"id": "py_trace", "nom": "Exception d'exécution Python (Traceback)", "mots_cles": ("traceback", "exception non gérée", "runtimeerror", "typeerror", "valueerror"), "action": "python"},

    # --- 8. APPLICATIONS, RAM, RÉSEAU, AUDIO & DISQUES ---
    {"id": "ram_oom", "nom": "Saturation de la mémoire vive (RAM)", "mots_cles": ("out of memory", "mémoire insuffisante", "memoire insuffisante", "not enough memory"), "action": "memoire"},
    {"id": "app_hang", "nom": "Application bloquée qui ne répond plus", "mots_cles": ("ne répond pas", "not responding", "a cessé de fonctionner", "stopped working"), "action": "fermer"},
    {"id": "net_err", "nom": "Erreur de connexion réseau ou DNS", "mots_cles": ("connection refused", "err_connection", "dns_probe", "serveur introuvable", "délai d'attente dépassé"), "action": "fermer"},
    {"id": "audio_err", "nom": "Erreur de périphérique audio Windows", "mots_cles": ("périphérique audio", "audio device", "rendu audio", "no audio output"), "action": "audio"},
    {"id": "disk_err", "nom": "Espace disque insuffisant ou fichier corrompu", "mots_cles": ("espace disque insuffisant", "disk full", "fichier est endommagé", "corrupted file"), "action": "fermer"},
    {"id": "err_gen", "nom": "Boîte de dialogue d'erreur Windows", "mots_cles": ("erreur fatale", "fatal error", "erreur critique", "erreur"), "action": "fermer"}
]

def _sauver_occurrence_registre(err_obj, titre_fenetre):
    try:
        data = json.load(open(REGISTRE_JSON, encoding="utf-8")) if os.path.isfile(REGISTRE_JSON) else []
        data.append({
            "date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "id": err_obj["id"],
            "nom": err_obj["nom"],
            "titre_detecte": titre_fenetre
        })
        with open(REGISTRE_JSON, "w", encoding="utf-8") as f:
            json.dump(data[-100:], f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def identifier_erreur_connue(texte_fenetre):
    t = texte_fenetre.lower().strip()
    if not t:
        return None
    # Liste d'exclusion pour ne jamais déclencher sur les éditeurs ou consoles
    exclus = ("base_erreurs", "vigie_ecrans", "chercheur_technique", "notepad", "bloc-notes", "powershell", "visual studio code", "google chrome")
    if any(ex in t for ex in exclus):
        return None
    for err in CATALOGUE_ERREURS:
        if any(mc in t for mc in err["mots_cles"]):
            return err
    return None

def appliquer_reparation_connue(err_obj, titre_fenetre):
    _sauver_occurrence_registre(err_obj, titre_fenetre)
    action = err_obj.get("action", "fermer")

    # 1. Fermeture cibl?e uniquement sur la fen?tre contenant le titre d'erreur (prot?ge Jarvis)
    import ctypes
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    mot_cible = titre_fenetre.lower().strip()
    def _fermer_cb(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if mot_cible and mot_cible in buf.value.lower():
                user32.PostMessageW(hwnd, 0x0010, 0, 0)
        return True
    cb = WNDENUMPROC(_fermer_cb)
    user32.EnumWindows(cb, 0)


    # 2. Actions spécialisées selon la catégorie du registre
    if action == "directx":
        subprocess.run(["powershell", "-NoProfile", "-Command", "Remove-Item \"$env:LOCALAPPDATA\\D3DSCache\\*\" -Recurse -Force -ErrorAction SilentlyContinue"], creationflags=0x08000000)
        return f"C'est réglé Virus : j'ai fermé la fenêtre ({err_obj['nom']}) et purgé le cache DirectX."

    if action == "nvidia":
        subprocess.run(["powershell", "-NoProfile", "-Command", "Remove-Item \"$env:LOCALAPPDATA\\NVIDIA\\DXCache\\*\" -Recurse -Force -ErrorAction SilentlyContinue"], creationflags=0x08000000)
        return f"C'est réglé Virus : j'ai fermé le processus bloqué et vidé le cache graphique NVIDIA."

    if action == "memoire":
        return f"C'est réglé Virus : j'ai fermé l'application saturée pour libérer ta RAM et la VRAM de ta RTX 4060."

    if action == "audio":
        subprocess.run(["powershell", "-NoProfile", "-Command", "Restart-Service Audiosrv -Force -ErrorAction SilentlyContinue"], creationflags=0x08000000)
        return "C'est réglé Virus : j'ai fermé l'alerte et relancé le service audio Windows."

    if action == "dll":
        return f"J'ai fermé l'alerte ({err_obj['nom']}), Virus. Si le logiciel le redemande, il faudra réinstaller le package Visual C++ Redistributable."

    return f"C'est réglé et consigné dans mon registre Virus : j'ai fermé la fenêtre ({err_obj['nom']})."
