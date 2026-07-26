# Bandcamp Release Snippets & Wishlist

Parcourt les mails de sortie Bandcamp (Gmail), génère des extraits audio courts par piste
(+ lecture intégrale), les fait écouter depuis une interface (PC + mobile via tunnel),
et permet de liker (wishlist) la track en un clic.

Spec complète (v0.5, prête à coder) : [`docs/spec.md`](docs/spec.md).

## État (scaffold)
- [x] Découpage snippets (ffmpeg) — implémenté et testé
- [x] Parsing `data-tralbum` d'une page release — implémenté
- [x] Construction requête Gmail + extraction de l'URL de release — implémenté
- [x] Modèle de données + routes API (squelette)
- [ ] OAuth Gmail (à câbler en local)
- [ ] Endpoint wishlist Bandcamp (à capturer depuis l'onglet Réseau — voir spec §3.5)
- [ ] Front complet + PWA + tunnel

## Démarrage
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
# UI : http://localhost:8000  (mobile : via tunnel Tailscale)
```

## Prérequis
- Python 3.10+
- `ffmpeg` / `ffprobe` dans le PATH
- Un projet Google Cloud avec l'API Gmail activée (OAuth desktop) — cf. spec §8
