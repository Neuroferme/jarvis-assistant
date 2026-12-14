@echo off
chcp 65001 >nul
title Connexion Gemini pour Jarvis
echo ==========================================
echo   Connexion de Jarvis a Gemini (une seule fois)
echo ==========================================
echo.
echo 1) Installation de l'outil du navigateur de Jarvis...
"{{PYTHON}}" -m pip install --quiet playwright
if errorlevel 1 (
  echo Echec de l'installation. Envoie ce message a Claude.
  pause
  exit /b 1
)
set "CHROME="
for %%P in ("%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "%LocalAppData%\Google\Chrome\Application\chrome.exe") do if exist %%P set "CHROME=%%~P"
if not defined CHROME (
  echo Chrome est introuvable. Envoie ce message a Claude.
  pause
  exit /b 1
)
if exist "{{INSTALL}}\profil_gemini" ren "{{INSTALL}}\profil_gemini" "profil_gemini_ancien_%RANDOM%"
mkdir "{{INSTALL}}\profil_gemini"
echo.
echo 2) Une fenetre Chrome va s'ouvrir sur Gemini.
echo    Clique sur "Se connecter" EN HAUT A DROITE de la page Gemini (pas dans Chrome).
echo    Si Chrome propose d activer la synchronisation, refuse.
echo    Puis verifie que tu peux ecrire a Gemini.
echo    Ensuite FERME cette fenetre Chrome (la croix) et reviens ici.
echo.
start "" /wait "%CHROME%" --user-data-dir="{{INSTALL}}\profil_gemini" --disable-sync --disable-extensions --no-first-run --no-default-browser-check "https://gemini.google.com/app"
echo.
echo Termine. Tu peux relancer Jarvis.
pause
