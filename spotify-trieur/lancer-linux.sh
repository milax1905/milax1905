#!/bin/sh
# Lance le Trieur Spotify sous Linux :  sh lancer-linux.sh
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  exec python3 app/trieur_spotify.py
fi
echo "Python 3 n'est pas installé. Installe-le avec le gestionnaire de paquets de ta distribution."
exit 1
