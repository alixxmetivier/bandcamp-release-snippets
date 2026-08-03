# Bandcamp Release Snippets & Wishlist

Parcourt les mails de sortie Bandcamp (Gmail), génère des extraits audio courts par
piste (+ lecture intégrale), les fait écouter depuis une interface (PC + mobile via
tunnel), et permet de liker (wishlist) la track en un clic.

Spec complète (v0.5, prête à coder) : [`docs/spec.md`](docs/spec.md).

## État
Implémenté et testé :
- [x] Découpage snippets ffmpeg (`-c copy`), positions 15/38/62/85 % + garde-fous
- [x] Parsing `data-tralbum` (détection des pistes « achat uniquement »)
- [x] Client Gmail : OAuth desktop, listing, décodage HTML, extraction release+pochette, corbeille
- [x] Fetch + download Bandcamp (idempotent) + orchestrateur d'ingestion (retry/backoff)
- [x] Coffre chiffré des secrets (Fernet)
- [x] API FastAPI complète : profil, sessions, next, releases, audio snippet, piste entière (Range), like
- [x] Front « une release à la fois » + PWA (manifest + service worker)

À finaliser en local (dépend de tes accès) :
- [ ] `secrets/credentials.json` (projet Google Cloud + API Gmail) pour activer l'ingestion
- [ ] Endpoint wishlist exact à **capturer** (DevTools) — plumbing prêt, cf. spec §15
- [ ] Import de l'auth Bandcamp (cookies + fan_id + crumb) dans le coffre chiffré

## Démarrage
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# UI : http://localhost:8000  (accès distant : via Tailscale, cf. §Accès distant)
```
> On borne l'écoute sur `127.0.0.1` : l'app n'est **pas** exposée sur le réseau local.
> L'accès depuis le téléphone / l'extérieur passe par Tailscale (HTTPS), cf. ci-dessous.
L'app démarre même sans configuration : `POST /sessions` renverra simplement une note
« Gmail non configuré » et `/like` restera `pending` tant que l'auth Bandcamp n'est pas importée.

## Configuration
1. **Gmail** — Google Cloud : activer l'API Gmail, créer un OAuth client *Desktop*,
   déposer `credentials.json` dans `backend/secrets/`. Au premier `POST /sessions`,
   le consentement s'ouvre et `token.json` est créé (scope `gmail.modify`). Cf. spec §13.
2. **Wishlist / auth Bandcamp** — outil de login navigateur (Playwright) :
   ```bash
   pip install playwright && python -m playwright install chromium
   python backend/setup_bandcamp.py  # ou, depuis backend/ : python setup_bandcamp.py
   ```
   Connecte-toi dans la fenêtre : cookies + fan_id sont chiffrés dans `backend/secrets/`,
   quel que soit le dossier courant.
   Reste à confirmer une fois l'URL/payload exacts du cœur (DevTools) dans `app/services/bandcamp.py`. Cf. spec §15.
> **Ordre important** : effectue les deux étapes d'auth ci-dessus **depuis le PC**
> (elles ouvrent un navigateur local) *avant* de compter sur l'accès distant. Une fois
> `token.json` et `bandcamp_auth.enc` créés, les sessions lancées à distance n'ouvrent
> plus de fenêtre et se rafraîchissent seules.

## Accès distant (Tailscale)
But : atteindre l'UI depuis tes propres appareils (téléphone, portable) **depuis n'importe où**,
en HTTPS, **sans rien exposer publiquement** et sans ajouter de mot de passe à l'app — le
tailnet est privé à tes appareils. L'HTTPS est aussi requis pour garder l'écran allumé
(Screen Wake Lock) sur mobile.

1. **Sur le PC** : installer Tailscale, `tailscale up`. Dans la console d'admin du tailnet,
   activer **MagicDNS** et **HTTPS Certificates** (nécessaire pour le certificat TLS).
2. **Sur chaque appareil** (téléphone/portable) : installer Tailscale et se connecter au **même** tailnet.
3. **Lancer + exposer** (depuis `backend/`, venv actif) :
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   tailscale serve --bg 8000   # https://<machine>.<tailnet>.ts.net -> 127.0.0.1:8000
   ```
   Accès depuis n'importe quel appareil connecté : `https://<machine>.<tailnet>.ts.net/`.
   Vérifier le mapping : `tailscale serve status`.
4. **(Option) rester dispo tant que le PC est allumé** : une tâche *Planificateur de tâches*
   Windows (déclencheur « À l'ouverture de session ») qui lance uvicorn depuis le venv — voir
   `backend/run.ps1`. `tailscale serve --bg` persiste déjà après redémarrage ; seul uvicorn
   a besoin de la tâche planifiée.

> ⚠️ **Ne pas** activer `tailscale funnel` (exposition publique) en l'état : l'app n'a
> **aucune authentification** ; une URL publique laisserait n'importe qui lire ta boîte
> Gmail et mettre des mails à la corbeille. Ajoute d'abord un login si tu veux du public.

## Prérequis
- Python 3.9+
- `ffmpeg` / `ffprobe` dans le PATH
