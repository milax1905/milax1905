# Trieur Spotify

Une petite application pour ton ordinateur qui range tes titres Spotify dans des
playlists **par genre musical** : Rap FR, Rap US, House, Techno, Rock, Pop FR…

- Elle lit une ou plusieurs playlists (et/ou tes titres likés), même avec plus de 2 000 titres.
- Elle **complète les playlists que tu as déjà commencé à trier** : si un artiste y est déjà, ou si
  le genre correspond, les titres y sont ajoutés au lieu de créer une playlist en double.
- Elle te montre un **aperçu** que tu peux corriger (déplacer des titres, renommer, fusionner)
  avant de valider.
- Elle **se souvient de ce qu'elle a rangé** : quand tu la relances plus tard, les titres déjà rangés
  restent où ils sont et seuls les nouveaux te sont proposés.
- Elle **ne supprime rien** et ne touche pas à ta playlist d'origine. Aucun titre n'est ajouté en double.

L'interface s'ouvre dans ton navigateur, mais tout tourne sur ton ordinateur.

## Ce qu'il te faut

1. **Un abonnement Spotify Premium.** C'est une règle de Spotify depuis 2026 : les applications
   personnelles ne fonctionnent qu'avec un compte Premium. Avec un compte gratuit, Spotify refuse l'accès.
2. **Python 3.8 ou plus récent** (gratuit). Rien d'autre à installer.
   - **Windows** : ouvre <https://www.python.org/downloads/>, clique sur le bouton de téléchargement,
     ouvre le fichier téléchargé et valide l'installation. Selon l'installateur que le site te donne :
     s'il affiche une case **« Add python.exe to PATH »**, coche-la avant de continuer ; s'il ouvre une
     fenêtre noire qui pose des questions en anglais, appuie sur **Entrée** à chaque question.
   - **Mac** : télécharge-le sur <https://www.python.org/downloads/>. Après l'installation, ouvre le
     dossier *Applications > Python 3.x* et lance **Install Certificates.command** (une seule fois, conseillé).
   - **Linux** : Python 3 est en général déjà installé.

## Lancer l'application

1. **Décompresse le fichier ZIP** de l'application où tu veux, par exemple dans *Documents*
   (Windows : clic droit sur le ZIP > *Extraire tout*). Ne lance pas l'appli depuis l'intérieur du ZIP.
2. Dans le dossier obtenu, double-clique sur le lanceur :
   - Windows : **`Lancer-Windows.bat`** (si Windows affiche « Windows a protégé votre ordinateur »,
     clique sur *Informations complémentaires* puis *Exécuter quand même*). Au tout premier lancement,
     il arrive que Python finisse de s'installer pendant une minute ou deux : laisse faire ;
   - Mac : **`Lancer-Mac.command`** (la première fois : clic droit > *Ouvrir*). Si le Mac refuse quand même,
     ouvre l'application *Terminal*, tape `python3 ` (avec l'espace), fais glisser le fichier
     `app/trieur_spotify.py` dans la fenêtre, puis appuie sur Entrée ;
   - Linux : `sh lancer-linux.sh`.
3. Une fenêtre noire s'ouvre et ton navigateur affiche l'application à l'adresse
   `http://127.0.0.1:8888`. **Laisse la fenêtre noire ouverte** tant que tu utilises l'appli.

## Première utilisation : relier l'appli à Spotify (5 minutes, une seule fois)

Spotify demande à chacun de déclarer sa propre « application ». L'appli te guide à l'écran :

1. Ouvre le [tableau de bord développeur Spotify](https://developer.spotify.com/dashboard) et connecte-toi.
2. Clique sur **Create app**.
3. Mets le nom et la description que tu veux. Dans **Redirect URIs**, colle exactement
   `http://127.0.0.1:8888/callback` puis clique sur **Add**. Coche **Web API**, accepte les conditions, **Save**.
4. Copie le **Client ID** de ton application et colle-le dans le Trieur.
5. Clique sur **Se connecter à Spotify** et accepte.

Ne partage jamais le « Client secret » : l'appli n'en a pas besoin et ne te le demandera pas.

## Utilisation

1. **Coche ce que tu veux trier** : ta grosse playlist, tes titres likés, ou plusieurs.
2. **Coche tes playlists déjà rangées par genre** (facultatif). Ne coche pas les playlists
   « mélangées » (soirée, sport…), sinon l'appli y enverrait les autres titres des mêmes artistes.
   Celles que l'appli reconnaît sont cochées d'office : celles qu'elle a créées ou déjà complétées
   et, la première fois, celles qui portent un nom de genre comme « Rap FR ». Décoche celles qui ne
   doivent pas l'être.
3. Lance l'analyse. La première fois, elle prend en général 5 à 10 minutes pour 2 000 titres (un bon
   millier d'artistes). Les résultats sont gardés en mémoire : les fois suivantes, c'est immédiat. Tu peux
   cliquer sur « Voir le résultat maintenant » sans attendre la fin : les artistes les plus présents dans
   tes titres sont cherchés en premier, et relancer l'analyse plus tard reprend là où elle s'est arrêtée.
4. **Vérifie l'aperçu.** Choisis le niveau de détail (grandes familles ou détaillé) et la taille
   minimum d'une playlist ; clique sur une playlist pour voir ses titres, les déplacer, la renommer
   ou la fusionner avec une autre. Un clic sur le nom d'un artiste coche tous ses titres.
5. Clique sur **Créer les playlists**. Elles apparaissent dans ta bibliothèque Spotify (privées par défaut).

## Les fois suivantes : ranger seulement les nouveautés

Tu as ajouté de nouveaux titres à ta grosse playlist ou à tes titres likés ? Relance l'appli puis
clique sur **Lancer l'analyse** : ta sélection de la dernière fois est déjà cochée.

- **Les titres déjà rangés restent où ils sont.** L'appli ne déplace et ne retire jamais rien : elle
  ajoute seulement les nouveaux titres, à la fin de la playlist de leur genre.
- L'aperçu ne propose que les **nouveaux titres**. S'il n'y a rien de nouveau, il te le dit et il n'y
  a rien à valider. S'il n'y a aucune playlist à créer, le bouton s'appelle « Ajouter aux playlists ».
- Les playlists de genre que l'appli a créées ou complétées sont **reconnues et cochées toutes seules**,
  y compris celles créées avec une version précédente. Si l'une d'elles ne doit plus être complétée,
  décoche-la : l'appli s'en souviendra.
- Un titre que tu as **retiré à la main** d'une playlist de genre n'y est pas remis. L'aperçu te le
  signale, avec un bouton pour le ranger à nouveau si c'était une erreur.
- Si tu **supprimes** une playlist de genre dans Spotify, ses titres te sont proposés à nouveau.
- Rien ne se fait tout seul : l'appli ne range que lorsque tu la lances et que tu valides l'aperçu.

## D'où viennent les genres ?

Spotify ne communique plus les genres aux applications personnelles (changement de 2026). L'appli
interroge donc deux bases publiques et gratuites, sans compte ni clé :

- **[MusicBrainz](https://musicbrainz.org)** : étiquettes de genre et pays de chaque artiste. C'est
  ce qui permet de séparer Rap FR / Rap US / Rap UK ou House / Techno. Ce service n'accepte qu'une
  question par seconde : l'appli regroupe donc les artistes par paquets de quelques dizaines. Elle les
  retrouve par leur page Spotify, sinon par le code ISRC de leurs titres, et en dernier par leur nom.
- **[Deezer](https://developers.deezer.com/api)** : genre le plus fréquent sur les albums de l'artiste,
  plus large, utilisé en complément et en secours.

Deux indices complètent ces bases pour reconnaître les artistes francophones : le code ISRC des titres
(il indique le pays du label) et la langue des titres.

Ce qui est envoyé à ces services se limite à des informations publiques sur les artistes : leur nom,
l'adresse de leur page Spotify (pour MusicBrainz), un titre et le code d'enregistrement (ISRC) de quelques
titres. Rien sur toi ni sur ton compte.

### Limites à connaître

- Le genre est celui de **l'artiste**, pas de chaque morceau : un rappeur qui sort un titre pop reste classé en rap.
- Les petits artistes peu connus peuvent ne pas être trouvés : leurs titres vont dans
  « À trier (non classé) », que tu peux répartir à la main dans l'aperçu.
- Deux artistes qui portent le même nom peuvent être confondus. Dans l'aperçu, la raison du classement
  est écrite sous chaque titre ; clique sur le nom de l'artiste pour cocher tous ses titres et les déplacer.
- Les fichiers locaux et les podcasts sont ignorés (Spotify ne permet pas de les ajouter).
- Les playlists créées par quelqu'un d'autre ne sont pas lisibles (restriction Spotify de 2026).

## En cas de problème

| Message ou symptôme | Solution |
| --- | --- |
| « INVALID_CLIENT: Invalid redirect URI » | Dans le tableau de bord Spotify, l'adresse doit être exactement `http://127.0.0.1:8888/callback` (pas `localhost`). |
| « Spotify exige un abonnement Premium » | Le compte qui a créé l'application doit être Premium. |
| « Ce compte n'est pas autorisé » | Connecte-toi avec le compte qui a créé l'application, ou ajoute l'autre compte dans *User Management* sur le tableau de bord. |
| « Spotify limite temporairement ton application » | Tu as atteint le quota de Spotify : attends le temps indiqué puis relance. Rien n'est perdu ni ajouté en double. |
| Mac : « certificats de sécurité manquants » | Lance *Install Certificates.command* dans *Applications > Python 3.x*. |
| « certificat de sécurité refusé » | Cela vient en général d'un antivirus ou d'un réseau (école, entreprise) qui inspecte les connexions sécurisées. Essaie depuis un autre réseau, ou exclus Python de l'analyse HTTPS dans les réglages de ton antivirus. |
| Windows : le lanceur dit que Python n'est pas installé alors que tu viens de l'installer | Redémarre l'ordinateur puis relance `Lancer-Windows.bat`. Si rien ne change, ouvre le dossier `app` et double-clique sur `trieur_spotify.py`. |
| La page ne s'ouvre pas | Ouvre à la main l'adresse affichée dans la fenêtre noire. |
| Autre erreur | Le détail est dans `donnees/journal.txt` (il ne contient aucun mot de passe). |

## Tes données

Tout reste sur ton ordinateur, dans le dossier `donnees/` :

- `session.json` : ta connexion Spotify. **Ne partage pas ce fichier.** Le bouton « Déconnexion » l'efface.
- `cache_genres.json` : les genres déjà trouvés, pour aller plus vite la fois suivante (gardés 6 mois).
- `rangement.json` : ce que l'appli a déjà rangé (quelles playlists, quels titres) et ta dernière
  sélection. C'est ce qui lui permet de ne proposer que les nouveautés.
- `journal.txt` : le journal technique.

Pour tout effacer, supprime le dossier `donnees/`. Pour retirer l'accès côté Spotify : *Compte Spotify > Applications*.

**Passer à une nouvelle version :** ferme l'appli, décompresse la nouvelle version, puis copie le dossier
`donnees` de l'ancien dossier dans le nouveau. Ta connexion Spotify, les genres déjà trouvés et la mémoire
de ce qui est rangé sont conservés.

Les playlists créées avec une version d'avant la 1.2 sont reconnues elles aussi (à leur description ou à
leur nom) : leurs titres ne sont pas proposés une deuxième fois. En revanche, ces versions ne notaient pas
ce qu'elles rangeaient : un titre que tu avais retiré à la main d'une playlist de genre avant ton premier
rangement avec la 1.2 peut être proposé encore une fois.

## Pour les curieux

```
app/trieur_spotify.py   serveur local, connexion Spotify (PKCE), lecture et création des playlists
app/genres.py           règles étiquette -> famille / sous-genre
app/tri.py              construction du plan de rangement
app/interface.html      l'interface
tests/                  tests (faux Spotify, données réelles capturées sur Deezer et MusicBrainz)
```

Lancer les tests : `python3 -m unittest discover -s tests`
