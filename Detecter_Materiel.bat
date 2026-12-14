@echo off
cd /d "%~dp0"
"{{PYTHON}}" scripts\detecter_materiel.py > sortie_materiel.txt 2>&1
type sortie_materiel.txt
echo.
echo Resultat enregistre dans profil_materiel.json
pause
