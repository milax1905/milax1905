@echo off
setlocal
title Trieur Spotify
cd /d "%~dp0"

if not exist "app\trieur_spotify.py" goto nozip

set "PYEXE="
call :essai py -3
if not defined PYEXE call :essai python
if not defined PYEXE call :essai python3
if not defined PYEXE goto nopython

%PYEXE% "app\trieur_spotify.py"
if errorlevel 1 pause
goto :eof

:essai
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
if not errorlevel 1 set "PYEXE=%*"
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
echo.
echo  Python n'est pas installe sur cet ordinateur (ou il est trop ancien).
echo.
echo  1. Installe Python 3 depuis https://www.python.org/downloads/
echo     IMPORTANT : au debut de l'installation, coche la case
echo     "Add python.exe to PATH".
echo  2. Relance ensuite ce fichier.
echo.
echo  La page de telechargement va s'ouvrir dans ton navigateur.
echo.
start "" "https://www.python.org/downloads/"
pause
