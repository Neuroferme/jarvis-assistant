@echo off
chcp 65001 >nul
title Connexion Mistral pour Jarvis
echo ==========================================
echo   Connexion de Jarvis a Mistral (une seule fois)
echo ==========================================
echo.
"{{PYTHON}}" -m pip install --quiet playwright
set "CHROME="
for %%P in ("%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "%LocalAppData%\Google\Chrome\Application\chrome.exe") do if exist %%P set "CHROME=%%~P"
if not defined CHROME (
  echo Chrome est introuvable. Envoie ce message a Claude.
  pause
  exit /b 1
)
if not exist "{{INSTALL}}\profil_mistral" mkdir "{{INSTALL}}\profil_mistral"
echo Une fenetre Chrome va s'ouvrir sur Mistral.
echo  - Cree un compte GRATUIT (ou connecte-toi) sur la page Mistral.
echo  - Si Chrome propose la synchronisation, refuse.
echo  - Verifie que tu peux ecrire une question a Mistral et qu'il repond.
echo  - Ensuite FERME cette fenetre Chrome (la croix) et reviens ici.
echo.
start "" /wait "%CHROME%" --user-data-dir="{{INSTALL}}\profil_mistral" --disable-sync --disable-extensions --no-first-run --no-default-browser-check "https://chat.mistral.ai/chat"
echo.
echo Termine. Lance maintenant Test_Mistral_Jarvis.bat
pause
