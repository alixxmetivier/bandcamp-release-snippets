# Bandcamp Release Snippets & Wishlist

Parcourt les mails de sortie Bandcamp (Gmail), génère des extraits audio courts par
piste (+ lecture intégrale), les fait écouter depuis une interface web locale (sur le
PC), et permet de liker (wishlist) la track en un clic.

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
# UI : http://localhost:8000
```
> App **locale** : l'écoute est bornée sur `127.0.0.1`, accessible uniquement depuis
> le navigateur du PC (pas d'exposition réseau, pas d'accès distant).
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

## Prérequis
- Python 3.9+
- `ffmpeg` / `ffprobe` dans le PATH
