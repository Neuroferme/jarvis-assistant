# -*- coding: utf-8 -*-
"""Lire a voix haute le texte de la fenetre qui est devant (bloc-notes, pense-bete, page web, mail...).
Methode 1 : l'accessibilite de Windows (UI Automation) donne le vrai texte, sans les boutons ni les menus.
Methode 2 (si la 1 ne donne rien) : lecture de l'image de la fenetre par l'OCR de Windows, en ignorant la barre du haut et les mots isoles."""
import os, re, sys, json, subprocess, ctypes, ctypes.wintypes

_PROCESSUS_A_IGNORER = {"python.exe", "pythonw.exe", "cmd.exe", "conhost.exe", "windowsterminal.exe", "powershell.exe", "pwsh.exe", "openconsole.exe"}
_CLASSES_A_IGNORER = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"}
MAX_CARACTERES = 8000


def _exe_de_fenetre(h):
    try:
        k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
        pid = ctypes.wintypes.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        ph = k32.OpenProcess(0x1000, False, pid.value)
        if not ph:
            return ""
        buf = ctypes.create_unicode_buffer(520)
        n = ctypes.wintypes.DWORD(520)
        ok = k32.QueryFullProcessImageNameW(ph, 0, buf, ctypes.byref(n))
        k32.CloseHandle(ph)
        return os.path.basename(buf.value).lower() if ok else ""
    except Exception:
        return ""


def titre_fenetre(h):
    try:
        n = ctypes.windll.user32.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 2)
        ctypes.windll.user32.GetWindowTextW(h, buf, n + 1)
        return buf.value
    except Exception:
        return ""


def _convient(h):
    u = ctypes.windll.user32
    if not u.IsWindowVisible(h) or u.IsIconic(h):
        return False
    if not titre_fenetre(h).strip():
        return False
    cls = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(h, cls, 255)
    if cls.value in _CLASSES_A_IGNORER:
        return False
    if _exe_de_fenetre(h) in _PROCESSUS_A_IGNORER:
        return False
    r = ctypes.wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return (r.right - r.left) >= 200 and (r.bottom - r.top) >= 100


def fenetre_a_lire():
    """La fenetre principale devant les autres : celle qui a le focus, sinon la premiere en dessous qui n'est pas Jarvis."""
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    essais = 0
    while h and essais < 60:
        if _convient(h):
            return h
        h = u.GetWindow(h, 2)            # GW_HWNDNEXT : la fenetre juste en dessous
        essais += 1
    return None


_PS_UIA = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$ae = [System.Windows.Automation.AutomationElement]
$root = $ae::FromHandle([IntPtr]%d)
$ct = [System.Windows.Automation.ControlType]
$props = @(
  (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, $ct::Document)),
  (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, $ct::Edit)),
  (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, $ct::Text)),
  (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, $ct::Hyperlink))
)
$cond = New-Object System.Windows.Automation.OrCondition([System.Windows.Automation.Condition[]]$props)
$els = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$out = New-Object System.Collections.ArrayList
$n = 0
foreach ($e in $els) {
  $n++; if ($n -gt 1500) { break }
  try {
    if ($e.Current.IsOffscreen) { continue }
    if ($e.Current.IsPassword) { continue }
    $t = $e.Current.ControlType.ProgrammaticName
    $txt = ''
    if ($t -eq 'ControlType.Document' -or $t -eq 'ControlType.Edit') {
      $p = $null
      if ($e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { $txt = $p.DocumentRange.GetText(%d) }
      if (-not $txt) {
        $v = $null
        if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$v)) { $txt = $v.Current.Value }
      }
    } else { $txt = $e.Current.Name }
    if ($txt) { [void]$out.Add([pscustomobject]@{ t = $t.Replace('ControlType.', ''); x = [string]$txt }) }
  } catch { }
}
ConvertTo-Json -Compress -InputObject @($out)
"""


def texte_uia(h, delai=25):
    """Texte brut de la fenetre via l'accessibilite de Windows. Renvoie '' si rien."""
    try:
        sortie = subprocess.check_output(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_UIA % (int(h), MAX_CARACTERES)],
                                         creationflags=0x08000000, timeout=delai, stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lecture_debug.json"), "w", encoding="utf-8") as f:
                f.write(sortie[:200000])
        except Exception:
            pass
        web = _exe_de_fenetre(h).replace(".exe", "") in _NAVIGATEURS
        return assembler(json.loads(sortie.strip() or "[]"), web)
    except Exception:
        return ""


_NAVIGATEURS = ("firefox", "chrome", "msedge", "brave", "opera", "vivaldi", "iexplore")


def garder_phrases(texte):
    """Page web : on garde les vraies phrases de l'article, pas les menus, liens et pieds de page."""
    for mini_mots, mini_car in ((8, 50), (5, 35)):
        vues, gardees = set(), []
        for l in texte.split("\n"):
            l = l.strip()
            if len(l) >= mini_car and len(l.split()) >= mini_mots and l not in vues:
                vues.add(l)
                gardees.append(l)
        if sum(len(l) for l in gardees) >= 200:
            return "\n".join(gardees)
    return texte


def assembler(elements, web=False):
    """Choisit les bons morceaux de texte : l'interieur de la page ou du document, pas les boutons ni les barres d'adresse."""
    if web:
        vus, para = set(), []
        for e in elements:
            x = (e.get("x") or "").strip()
            if e.get("t") == "Text" and len(x) >= 80 and x not in vus:
                vus.add(x)
                para.append(x)
        if sum(len(x) for x in para) >= 200:
            return nettoyer("\n".join(para))
    docs = [e["x"].strip() for e in elements if e.get("t") == "Document" and len((e.get("x") or "").strip()) >= 3]
    if docs:
        t = nettoyer("\n".join(docs))
        return garder_phrases(t) if web else t
    edits = [e["x"].strip() for e in elements if e.get("t") == "Edit" and len((e.get("x") or "").strip()) >= 12 and "\n" in (e.get("x") or "").strip() or
             (e.get("t") == "Edit" and len((e.get("x") or "").strip()) >= 60)]
    morceaux = list(edits)
    for e in elements:
        x = (e.get("x") or "").strip()
        if e.get("t") in ("Text", "Hyperlink") and len(x) >= 25 and x not in morceaux:
            morceaux.append(x)
    t = nettoyer("\n".join(morceaux))
    return garder_phrases(t) if web else t


def nettoyer(t):
    t = re.sub(r"https?://\S+", " lien ", t)
    t = t.replace("​", "").replace("﻿", "").replace("\xa0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t.strip()[:MAX_CARACTERES]


def texte_depuis_ocr(lignes, hauteur_image):
    """lignes = [(texte, x, y, largeur, hauteur)] lues par l'OCR. On enleve la barre du haut et les mots isoles (boutons, menus)."""
    gardees = []
    for txt, x, y, w, hh in sorted(lignes, key=lambda a: (a[2], a[1])):
        txt = txt.strip()
        if not txt or y < hauteur_image * 0.07:
            continue
        if len(txt.split()) >= 3 or len(txt) >= 18:
            gardees.append(txt)
    return nettoyer("\n".join(gardees))


def _phrases(par, taille):
    """Un paragraphe trop long est coupe sur une fin de phrase."""
    morceaux = []
    while len(par) > taille:
        coupe = max(par.rfind(". ", 0, taille), par.rfind("? ", 0, taille), par.rfind("! ", 0, taille))
        if coupe < taille * 0.4:
            coupe = par.rfind(" ", 0, taille)
        if coupe <= 0:
            coupe = taille
        morceaux.append(par[:coupe + 1].strip())
        par = par[coupe + 1:].strip()
    if par:
        morceaux.append(par)
    return morceaux


def decouper(texte, taille=650, max_par=1500):
    """Coupe le texte en morceaux a dire d'un coup, TOUJOURS a la fin d'un paragraphe : on regroupe les paragraphes courts,
    un paragraphe un peu long reste entier (jusqu'a max_par), un paragraphe enorme est coupe sur une fin de phrase."""
    morceaux, courant = [], ""
    for par in [p.strip() for p in texte.strip().split("\n") if p.strip()]:
        if len(par) > max_par:
            if courant:
                morceaux.append(courant)
                courant = ""
            morceaux.extend(_phrases(par, max_par))
        elif courant and len(courant) + 1 + len(par) > taille:
            morceaux.append(courant)
            courant = par
        else:
            courant = (courant + "\n" + par) if courant else par
    if courant:
        morceaux.append(courant)
    return morceaux


def nom_court(titre):
    """'sans titre - Bloc-notes' -> 'Bloc-notes' ; 'Accueil - Google Chrome' -> 'Google Chrome'."""
    t = (titre or "").strip()
    morceaux = re.split(r"\s[-–—]\s", t)
    n = morceaux[-1].strip() if len(morceaux) > 1 and len(morceaux[-1].strip()) >= 3 else t
    return n[:40]


def fenetres_par_ecran():
    """[(h, titre)] : la fenetre principale de chaque ecran qui en a une, de l'ecran le plus a gauche au plus a droite."""
    u = ctypes.windll.user32
    mons = []
    MonProc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.wintypes.RECT), ctypes.c_void_p)

    def cb_mon(hmon, hdc, rect, data):
        mons.append((rect.contents.left, rect.contents.top, hmon))
        return 1
    u.EnumDisplayMonitors(None, None, MonProc(cb_mon), 0)
    mons.sort(key=lambda m: (m[0], m[1]))
    rang = {m[2]: i for i, m in enumerate(mons)}
    trouves = {}
    u.MonitorFromWindow.restype = ctypes.c_void_p
    u.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.wintypes.DWORD]
    WinProc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def cb_win(h, _):
        try:
            if _convient(h):
                m = u.MonitorFromWindow(h, 2)
                if m in rang and rang[m] not in trouves:
                    trouves[rang[m]] = h
        except Exception:
            pass
        return 1
    u.EnumWindows(WinProc(cb_win), 0)
    return [(h, titre_fenetre(h)) for _i, h in sorted(trouves.items())]
