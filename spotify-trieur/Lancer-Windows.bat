@echo off
setlocal
title Trieur Spotify
cd /d "%~dp0"

if not exist "app\trieur_spotify.py" goto nozip

echo.
echo  Recherche de Python...
echo.

rem Avec le nouvel installateur de Python pour Windows (Python install manager),
rem le premier lancement peut telecharger Python : ses messages restent visibles.
set "PYEXE="
set "VISIBLE="
for %%I in (pymanager.exe) do if not "%%~$PATH:I"=="" set "VISIBLE=1"

call :essai py -3
set "VISIBLE="
if not defined PYEXE call :essai py
if not defined PYEXE call :essai python
if not defined PYEXE call :essai python3
if not defined PYEXE goto nopython

call %PYEXE% "app\trieur_spotify.py"
if not "%errorlevel%"=="0" pause
goto :eof

:essai
if defined VISIBLE goto essai_visible
call %* -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" <nul >nul 2>nul
goto essai_fin
:essai_visible
call %* -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)"
:essai_fin
if "%errorlevel%"=="0" set "PYEXE=%*"
goto :eof

:nozip
echo.
echo  Le dossier "app" est introuvable a cote de ce fichier.
echo.
echo  Tu as sans doute ouvert ce fichier directement depuis le fichier ZIP.
echo  Ferme cette fenetre, fais un clic droit sur le fichier ZIP, choisis
echo  "Extraire tout", puis lance "Lancer-Windows.bat" depuis le dossier
echo  obtenu.
echo.
pause
goto :eof

:nopython
echo  Python n'est pas installe sur cet ordinateur (ou il est trop ancien).
echo.
echo  1. La page https://www.python.org/downloads/ va s'ouvrir : clique sur
echo     le bouton de telechargement, ouvre le fichier telecharge et valide
echo     l'installation.
echo     - Si une case "Add python.exe to PATH" apparait, coche-la.
echo     - Si une fenetre noire pose des questions en anglais, appuie sur
echo       Entree a chaque question.
echo  2. Relance ensuite ce fichier.
echo.
start "" "https://www.python.org/downloads/"
pause
