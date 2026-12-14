@echo off
chcp 65001 >nul
title Test Mistral pour Jarvis
echo Test : Jarvis pose une question simple a Mistral (une petite fenetre va s'ouvrir, ne la touche pas).
echo Assure-toi que la fenetre Chrome de Mistral est FERMEE avant.
"{{PYTHON}}" "{{INSTALL}}\test_mistral.py" > "{{INSTALL}}\sortie_test_mistral.txt" 2>&1
type "{{INSTALL}}\sortie_test_mistral.txt"
echo.
echo Fini. Ecris "fait" a Claude.
pause
