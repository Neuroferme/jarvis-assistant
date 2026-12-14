@echo off
chcp 65001 >nul
title Raccordement de l'assistant aux mises a jour
cd /d "%~dp0"
echo.
echo  Raccordement de l'assistant aux mises a jour automatiques
echo  ---------------------------------------------------------
if not exist "scripts\discussion_fluide.py" (
  echo  Ce fichier doit etre place dans le dossier de l'assistant,
  echo  celui qui contient le dossier "scripts". Rien n'a ete modifie.
  echo.
  pause
  exit /b 1
)
set "PY="
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "$m = Select-String -Path 'Lancer_*.bat' -Pattern '^\s*\"(.+?python\.exe)\"\s+discussion_fluide' | Select-Object -First 1; if ($m) { $m.Matches[0].Groups[1].Value }"`) do set "PY=%%P"
if not defined PY set "PY=python"
echo  Telechargement du programme de mise a jour...
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/Neuroferme/jarvis-assistant/main/scripts/mise_a_jour.py' -OutFile 'scripts\mise_a_jour.py' } catch { exit 1 }"
if errorlevel 1 (
  echo  Impossible de se connecter a Internet. Rien n'a ete modifie.
  pause
  exit /b 1
)
echo  Mise a jour en cours (les reglages ne sont pas touches)...
"%PY%" "scripts\mise_a_jour.py" --raccorder
echo.
echo  Termine. Relance l'assistant comme d'habitude.
echo  Les anciens fichiers sont gardes dans le dossier Sauvegarde.
echo.
pause
