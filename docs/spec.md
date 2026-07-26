# Spec — Bandcamp Release Snippets & Wishlist

**Version :** 0.4 (brouillon)
**But :** parcourir les mails de sortie Bandcamp, générer des extraits audio courts pour chaque piste (+ écoute de la piste entière depuis le début), les écouter depuis une interface (PC + mobile), et liker (wishlist) la track en un clic.

---

## 1. Vue d'ensemble

```
Gmail (mails de release)
        │  parse HTML → URL de la release
        ▼
Page Bandcamp  ──► JSON data-tralbum ──► track_id, titre, URL mp3-128, durée
        │
        ▼
Download mp3-128 ──► ffmpeg ──► N snippets par piste
        │
        ▼
Backend (FastAPI, local) ◄──► UI web responsive / PWA (PC + mobile)
        │
        ▼
Bouton ❤️ ──► API interne fancollection (session Bandcamp) ──► wishlist

Session = N mails ──► file de releases ──► « Suivante » (release finie) ──► mail à la corbeille
(progression reprise si on s'arrête en route)
```

Tout tourne **en local sur le PC**. Le téléphone accède à la même interface via le réseau (voir §9). Les identifiants (token Gmail, cookies Bandcamp) ne quittent jamais la machine.

---

## 2. Faisabilité — déjà validée

- **Extraction du flux** : chaque page de release embarque un `<script data-tralbum>` contenant `trackinfo[].file["mp3-128"]` → URL directe vers le CDN `t4.bcbits.com`, MP3 128 kbps non chiffré. Mécanisme confirmé actif en 2026.
- **Découpage** : prouvé avec ffmpeg (`-ss <start> -t <len> -c copy`), instantané et sans ré-encodage.
- **Nuance** : le flux diffusé est en général la piste **complète** (quand l'artiste l'a rendue streamable), pas un court extrait — on génère donc nous-mêmes les snippets. Les pistes « achat uniquement » n'ont **aucun** flux : à marquer indisponibles.

---

## 3. Composants

### 3.1 Ingestion Gmail
- Gmail API, OAuth2 (client « desktop »), scope **`gmail.modify`** (lecture **+** mise à la corbeille — cf. §3.6).
- **Requête figée** : `from:noreply@bandcamp.com subject:"New release from"` (+ `newer_than` configurable). Le sujet contient toujours « New release from ».
- Tri par date croissante (les plus anciens d'abord) ; dédoublonnage par `message_id`.
- **Extraction de l'URL de release** depuis le corps HTML :
  - Le mail contient **deux** liens `*.bandcamp.com/album/...` : le lien de la **pochette / « check it out here »** (la vraie release) et un **« Buy Link »** qui peut pointer vers un **autre sous-domaine**.
  - Règle : prendre le lien portant `utm_source=album_release` (celui de la pochette). Ex. `https://mixcult.bandcamp.com/album/methodic-ep?...utm_source=album_release...`. Ignorer le « Buy Link ».
- **Ne pas** déduire le titre/artiste du sujet (« …who brought you Reel Phase EP » = un **achat passé**, pas la sortie). Le vrai titre/artiste vient du `data-tralbum` de la page (§3.2).

### 3.2 Résolution Bandcamp
- Fetch de la page release → parse `data-tralbum`.
- Récupère par piste : `track_id`, titre, `mp3-128` URL, durée, `item_id`/`item_type` (pour la wishlist), flag `purchase_only`.

### 3.3 Génération des snippets
- Télécharge le mp3-128, découpe **N** snippets de longueur **L** avec ffmpeg (`-c copy`).
- **Réglables** : longueur `L` (défaut **15 s**) et nombre `N` (défaut **4**).
- **Positions** : réparties uniformément entre 15 % et 85 % de la durée.
  - N=4 → 15 / 38 / 62 / 85 %
  - N=3 → 15 / 50 / 85 %
  - Formule : `pos_i = 15 + (85-15) * (i-1)/(N-1)` pour i = 1..N
- **Garde-fous** : si `pos% * durée + L > durée`, décaler à gauche ; si la piste est trop courte, réduire N et/ou L.
- **Piste complète** : le mp3-128 téléchargé pour le découpage est **conservé** (au lieu d'être jeté) et sert à la lecture intégrale depuis le début. Alternative si on veut économiser le disque : streamer directement depuis l'URL `t4.bcbits.com` sans stockage local (mais lecture locale = plus robuste et instantanée). Voir rétention en §7.

### 3.4 Backend / API (FastAPI)
- Sert l'UI, orchestre l'ingestion, sert les fichiers audio, exécute l'action wishlist.
- **API-first** : toute la logique (ingestion, snippets, états, wishlist) vit dans le backend derrière une API REST propre. L'UI web n'est qu'un client — un futur portage en **appli mobile native** consommerait la même API sans rien réécrire.

### 3.5 Action wishlist (« like »)
- API interne `https://bandcamp.com/api/fancollection/1/…` avec **session authentifiée** (cookies Bandcamp + `fan_id` + jeton `crumb`).
- ⚠️ L'endpoint exact d'**ajout** (clic sur le cœur) n'est pas documenté → **à capturer une fois** depuis l'onglet Réseau du navigateur lors d'un vrai clic wishlist, puis figé dans le code. La lecture (`wishlist_items` / `collection_items`) est, elle, connue.

### 3.6 Sessions, progression & suppression des mails
- **Session** : on traite au plus **`emails_per_session`** mails (réglable dans le profil), du plus ancien au plus récent.
- **Progression persistée** : chaque mail/release a un état, sauvegardé en base. Si on s'arrête en cours de session (fermeture de l'app, coupure), on **reprend là où on s'était arrêté** — les releases déjà préparées restent dans la file, on ne re-télécharge rien.
- **Cycle de vie d'une release** :
  `queued` (mail trouvé) → `ready` (snippets prêts) → `listened` (marquée écoutée) → `deleted` (mail à la corbeille).
- **Suppression du mail** : quand une release passe à `listened`, le mail Gmail correspondant est **mis à la corbeille** (`users.messages.trash`, réversible). Suppression définitive possible mais déconseillée (nécessiterait le scope complet `https://mail.google.com/`).
- **« Écoutée » = release terminée** : le marquage est au niveau **release** (pas piste — une release a plusieurs tracks). Une release passe à `listened` quand on **passe à la suivante** : l'action « Suivante » valide la release courante (→ corbeille du mail) et affiche la suivante. On avance donc release par release, une à la fois.
- Le passage à la corbeille étant réversible, un « retour arrière » reste possible.

---

## 4. Modèle de données (SQLite local)

- **profile** : `id`, `snippet_count` (N), `snippet_length_sec` (L, borné **15–45**), `emails_per_session`, `gmail_lookback_days`, `keep_full_track`
- **release** : `id`, `email_message_id`, `artist`, `title`, `url`, `cover_url`, `received_at`, `state` (`queued`/`ready`/`listened`/`deleted`/`error`), `listened_at`, `email_deleted_at`
- **track** : `id` (= track_id Bandcamp), `release_id`, `title`, `stream_url`, `duration_sec`, `item_id`, `item_type` (`a`/`t`), `purchase_only`, `full_file_path`
- **snippet** : `id`, `track_id`, `index`, `start_sec`, `length_sec`, `file_path`
- **wishlist_action** : `id`, `track_id`, `status` (`pending`/`done`/`error`), `error_msg`, `acted_at`
- **session** : `id`, `started_at`, `target_count`, `processed_count`, `current_release_id` (curseur pour la reprise), `status` (`running`/`paused`/`done`)

---

## 5. Endpoints backend

- `POST /sessions` — démarre/reprend une session : pull jusqu'à `emails_per_session` mails → résolution → snippets
- `GET /sessions/current` — session en cours : release courante + progression (repris au redémarrage)
- `POST /sessions/current/next` — valide la release courante (`listened` → corbeille du mail) et renvoie la suivante
- `GET /releases` — file des releases avec tracks + snippets + `state`
- `GET /snippets/{id}/audio` — sert le fichier audio du snippet
- `GET /tracks/{id}/audio` — sert la piste **complète** (lecture depuis le début ; supporte les requêtes `Range` pour le seek)
- `POST /like` — `{ item_id, item_type }` → wishlist via session Bandcamp
- `GET|PUT /profile` — N, longueur (15–45 s), `emails_per_session`, fenêtre Gmail, rétention piste complète

---

## 6. Interface

- **Une release à la fois** : vue centrée sur la release courante — ses pistes, chacune avec **▶️ Écouter en entier**, ses **N** snippets (lecteur audio) et un bouton **❤️**.
- Bouton **« Suivante → »** : valide la release courante comme écoutée (→ corbeille du mail) et charge la suivante de la file.
- États du bouton ❤️ : à liker / en cours / liké / erreur.
- Pistes « achat uniquement » : affichées mais grisées (pas de snippet).
- Barre de **progression de session** (« 3 / 10 traités ») + bouton **« Nouvelle session »** (`POST /sessions`).
- Responsive (mobile-first) ; installable en PWA.

---

## 7. Profil utilisateur & paramètres

Réglages persistés dans le **profil** (éditables depuis l'UI) :

| Paramètre | Défaut | Plage |
|---|---|---|
| Longueur d'un snippet (`L`) | 15 s | **15–45 s** |
| Nombre de snippets (`N`) | 4 | 1–8 |
| Mails traités par session (`emails_per_session`) | 10 | 1–∞ |
| Positions (% de la durée) | 15 → 85 %, réparti | — |
| Fenêtre Gmail (`newer_than`) | 30 jours | — |
| Conserver la piste complète (lecture intégrale) | oui | oui/non |

*Un seul profil pour l'usage perso ; le modèle reste extensible à plusieurs profils si besoin.*

---

## 8. Auth & secrets (tout en local)

- **Gmail** : OAuth2, `token.json` stocké localement, scope **`gmail.modify`** (nécessaire pour mettre les mails à la corbeille ; ne permet **pas** la suppression définitive, ce qui est plus sûr).
- **Bandcamp** : cookies de session (`identity`, etc.) + `fan_id` + `crumb`, capturés une fois depuis le navigateur, stockés dans un **fichier local chiffré**. Utilisés uniquement pour l'appel wishlist.

---

## 9. Déploiement & accès mobile

- Backend lancé sur le PC (`uvicorn`), UI servie par le même process.
- **Accès mobile — via tunnel (choisi)** : le backend reste sur le PC, joint depuis le téléphone par un tunnel.
  - **Tailscale** (recommandé) : réseau privé entre tes appareils, rien d'exposé publiquement → le plus sûr vu les identifiants stockés.
  - **Cloudflare Tunnel** : alternative si tu veux une URL publique (à protéger par auth).
  - Sur le même wifi, l'accès direct `http://<ip-du-pc>:8000` reste possible en bonus.
- **Alternative full-cloud** : possible, mais impliquerait de mettre le token Gmail + les cookies Bandcamp sur un serveur → déconseillé pour un usage perso.
- **Portage mobile natif (plus tard, non obligatoire)** : grâce à l'API-first (§3.4), une future appli native (iOS/Android, ex. React Native/Flutter) réutiliserait la même API REST. Rien à prévoir maintenant hormis garder cette séparation UI/API propre.

---

## 10. Points fragiles & CGU

- L'endpoint wishlist est **non officiel** et peut casser à tout changement côté Bandcamp → à isoler dans un module facilement corrigeable.
- L'extraction des flux de preview sort des CGU strictes ; pour un usage perso (prévisualiser des sorties déjà suivies, puis wishlister) c'est bénin, mais c'est la partie wishlist qui reste la plus instable.
- Rate-limiting : espacer les appels à Bandcamp (fetch page + like) pour éviter tout blocage.
- Suppression des mails : on utilise la **corbeille** (réversible ~30 j) plutôt qu'une suppression définitive, pour éviter toute perte accidentelle.

---

## 11. Jalons de dev

1. **POC extraction** : URL release → snippets (découpage déjà validé). *(quasi prêt)*
2. **Ingestion Gmail** : OAuth + parsing des mails → releases/tracks.
3. **Backend + UI** : liste + lecture des snippets.
4. **Like automatique** : capture de l'endpoint wishlist + appel authentifié.
5. **Packaging + mobile** : PWA responsive + accès via tunnel (Tailscale).

---

## 12. Questions ouvertes

1. ~~Filtre Gmail~~ ✅ résolu : `from:noreply@bandcamp.com subject:"New release from"`, lien de release = celui en `utm_source=album_release`.
2. ~~Déclencheur « écoutée »~~ ✅ résolu : au niveau **release**, déclenché par « Suivante » (release terminée → corbeille).
3. ~~Accès mobile~~ ✅ résolu : **tunnel** (Tailscale recommandé).
4. ~~Stockage des cookies Bandcamp~~ ✅ résolu : **fichier local chiffré**.

*Toutes les questions ouvertes sont tranchées — la spec est prête pour le dev.*
