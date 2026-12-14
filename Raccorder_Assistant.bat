@echo off
if "%~1"=="" goto relance
goto debut
:relance
start "Raccordement" cmd /k ""%~f0" go"
exit /b
:debut
chcp 65001 >nul
title Raccordement de l'assistant aux mises a jour
cd /d "%~dp0"
echo.
echo  Raccordement de l'assistant aux mises a jour automatiques
echo  ---------------------------------------------------------
echo  Dossier : %CD%
echo.
if exist "scripts\discussion_fluide.py" goto dossierok
echo  Ce fichier doit etre place dans le dossier de l'assistant,
echo  celui qui contient le dossier "scripts". Rien n'a ete modifie.
goto fin
:dossierok
set "PY="
for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do if exist "%%D\python.exe" set PY="%%D\python.exe"
if defined PY goto pyok
where py >nul 2>&1
if not errorlevel 1 set PY=py -3
if defined PY goto pyok
where python >nul 2>&1
if not errorlevel 1 set PY=python
if defined PY goto pyok
echo  Python est introuvable sur ce PC. Rien n'a ete modifie.
goto fin
:pyok
echo  Python trouve : %PY%
echo  Telechargement du programme de mise a jour...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/Neuroferme/jarvis-assistant/main/scripts/mise_a_jour.py' -OutFile 'scripts\mise_a_jour.py'"
if errorlevel 1 goto pasdinternet
echo  Mise a jour en cours, les reglages ne sont pas touches...
%PY% "scripts\mise_a_jour.py" --raccorder
echo.
echo  Termine. Relance l'assistant comme d'habitude.
echo  Les anciens fichiers sont gardes dans le dossier Sauvegarde.
goto fin
:pasdinternet
echo  Impossible de se connecter a Internet. Rien n'a ete modifie.
:fin
echo.
echo  Tu peux fermer cette fenetre.
