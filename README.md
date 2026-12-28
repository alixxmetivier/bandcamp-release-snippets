# Bandcamp Release Snippets & Wishlist

Fait défiler les sorties annoncées par les mails Bandcamp (Gmail), enchaîne tout seul des extraits
de chaque morceau dans le lecteur intégré officiel, et garde les coups de cœur à ajouter à la wishlist.

App **locale**, sur le PC uniquement (`127.0.0.1`). Rien n'est téléchargé depuis Bandcamp : c'est le
navigateur qui joue le lecteur officiel, piloté par une petite extension.

Conception : [`docs/spec.md`](docs/spec.md).

## Démarrage
```powershell
cd backend
.\run.ps1          # crée le venv au premier lancement ; UI : http://localhost:8000
```

## Configuration (une seule fois)
1. **Gmail** : dans Google Cloud, activer l'API Gmail, créer un client OAuth *Desktop* et déposer le
   fichier **brut** sous `backend/secrets/credentials.json`. Puis, depuis `backend/` : `.\setup_gmail.ps1`.
   > Projet Google Cloud en mode « Testing » : la connexion expire tous les 7 jours. L'app le signale ;
   > relancer `.\setup_gmail.ps1`.
2. **Lecture automatique** : dans Chrome, ouvrir `chrome://extensions`, activer le mode développeur,
   « Charger l'extension non empaquetée », choisir le dossier `extension/`. Après une mise à jour du
   projet, cliquer sur ↻ sur la carte de l'extension. Sans elle, l'écoute reste possible à la main.

## Utilisation
- `←` `→` release (aperçus de chaque côté), `↑` `↓` morceau, `espace` liker le morceau, `A` liker tout l'album.
- « Suivante » met le mail à la corbeille (décochable) ; « Annuler » ou « Précédente » l'en ressort.
- « Garder pour plus tard » renvoie la release en fin de file sans toucher au mail.
- Onglet **Prélikes** : « Liker » ouvre la page dans un onglet et clique sur le bouton wishlist, avec ta
  session Bandcamp de ce navigateur (il faut y être connecté). Pour les labels qui ont leur propre site,
  ou sans l'extension : « Ouvrir » la page, l'ajouter à la main, puis « C'est fait ».
  C'est l'album qui est liké si tous ses morceaux le sont, ou si un morceau liké n'est pas vendu seul
  (étiquette « album uniquement » à l'écoute).

## Prérequis
Python 3.9+, Chrome ou Edge.
