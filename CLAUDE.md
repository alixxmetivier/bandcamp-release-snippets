# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Language

The codebase, comments, commit messages, and `docs/spec.md` are written in **French**. Match that when writing comments and docstrings. `docs/spec.md` (v0.7) is the authoritative design document; code comments reference its sections (e.g. "cf. spec §15"). Consult it when a feature's intent is unclear.

## Commands

All commands run from `backend/`.

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# UI: http://localhost:8000  (redirects to /app/)
```

There is **no test suite, linter, or build step**.

## Prerequisites

- Python 3.9+ (code deliberately targets 3.9: use `Optional[X]`, not `X | None`, in runtime-evaluated hints).
- Chrome/Edge with the unpacked `extension/` loaded, for autoplay.

## Architecture

Single-user, **fully local** FastAPI app bound to `127.0.0.1`. The pipeline is:

```
Gmail release emails -> release URL -> SQLite queue
  -> UI embeds Bandcamp's official EmbeddedPlayer (…/EmbeddedPlayer/…/url=<release url>/)
  -> extension content script, inside that iframe, chains snippets (seek/click) and reports to the UI
  -> ❤️ = local "prelike" -> "Liker" in Prélikes: the extension opens the page in the user's own browser
     and clicks the wishlist button (bridge.js -> background.js -> like.js), only on a direct user click
```

**Bandcamp blocks non-browser clients** ("Client Challenge" / CAPTCHA on release pages, also seen with
Playwright). The server therefore never contacts Bandcamp: no scraping, downloads, ffmpeg or wishlist calls.
Do not reintroduce them or try to evade the challenge.

- `backend/app/main.py` — the entire API. Navigation routes all return the same `_state()` payload. Release
  `state`: `ready -> listened -> deleted` (mail trashed); `postponed_at` sends a `ready` release to the end of
  the queue. Trashing runs as a background task; `_mail_lock` + state re-check make "Annuler" race-free.
- `backend/app/services/ingest.py` — background, idempotent pull of new mails into the queue.
- `backend/app/services/gmail_client.py` — OAuth (`gmail.modify`), mail parsing, trash/untrash. Only
  `setup_gmail` may open the consent browser (`interactive=True`); the server raises `GmailAuthError`.
- `backend/app/services/likes.py` — groups prelikes; when every track of a release (`Release.track_ids`) is
  preliked, or one is `album_only` (not sold individually, so Bandcamp can only wishlist the album), the album
  is liked instead of the tracks.
- `backend/app/db.py` — `init_db` adds missing nullable columns to existing tables (no migration tool).
- `extension/player.js` — the postMessage protocol is documented at the top; it only acts when framed by
  `localhost:8000` / `127.0.0.1:8000`. Users must reload the unpacked extension after changes.
- `frontend/index.html` — static PWA, no build, mounted at `/app`. Mail/player data is untrusted: build DOM
  with `textContent` (`el()` helper), never `innerHTML`.

**Data:** SQLite at `backend/data/app.db`, secrets in `backend/secrets/` (both git-ignored). A default
`Profile` (id=1) holds `snippet_count` (1–8), `snippet_length_sec` (5–45) and `gmail_lookback_days`.

## Conventions

- `main.py` imports services lazily *inside* functions (no Google libs at startup). Keep this pattern.
- Endpoints return SQLModel objects or plain dicts; no separate response schemas.
