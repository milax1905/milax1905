#!/bin/sh
# Double-clique sur ce fichier pour lancer le Trieur Spotify sur Mac.
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  exec python3 app/trieur_spotify.py
fi
echo ""
echo "  Python 3 n'est pas installé sur ce Mac."
echo "  Installe-le depuis https://www.python.org/downloads/ puis relance ce fichier."
echo ""
open "https://www.python.org/downloads/" 2>/dev/null
printf "  Appuie sur Entrée pour fermer. "
read -r _
