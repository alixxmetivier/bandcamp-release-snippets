# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Language

The codebase, comments, commit messages, and `docs/spec.md` are written in **French**. Match that when writing comments and docstrings. `docs/spec.md` (v0.6) is the authoritative design document; code comments reference its sections (e.g. "cf. spec §15"). Consult it when a feature's intent is unclear.

## Commands

All commands run from `backend/`.

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
# UI: http://localhost:8000  (redirects to /app/)
```

One-time Bandcamp auth capture (needs a graphical display + Playwright):

```bash
pip install playwright && python -m playwright install chromium
python setup_bandcamp.py   # from backend/  (browser login -> encrypted cookies + fan_id)
```

There is **no test suite, linter, or build step** — the README's "testé" refers to manual validation, not automated tests.

## Remote access

Designed to run on the user's PC and be reached from their own devices over the internet via **Tailscale** (see README "Accès distant"). Serve with uvicorn bound to `127.0.0.1` (not `0.0.0.0` — the LAN must not reach it directly) and front it with `tailscale serve` for HTTPS on the private tailnet. Because the tailnet is private to the user's devices, the app deliberately has **no authentication** — do not add a public tunnel (`tailscale funnel`) or otherwise expose it publicly without adding a login first, since any caller can read Gmail and trash emails. HTTPS is also what makes the Screen Wake Lock in the frontend active. Gmail OAuth and the Bandcamp Playwright login both open a browser on the host, so they must be captured **once at the PC** before relying on remote access — afterwards `token.json` refresh and the httpx-based wishlist calls run headlessly.

## Prerequisites

- Python 3.9+ (code deliberately targets 3.9: `from __future__ import annotations` is used so `X | None` type hints don't break at runtime — preserve this when editing).
- `ffmpeg` and `ffprobe` on `PATH` (snippet slicing and duration probing shell out to them).

## Architecture

Single-user, **fully local** FastAPI app. Nothing leaves the machine; the phone reaches the same UI over the LAN (Tailscale). The pipeline is:

```
Gmail release emails -> parse HTML for release URL -> fetch Bandcamp page
  -> parse <script data-tralbum> JSON (track_id, mp3-128 stream URL, duration)
  -> download mp3-128 -> ffmpeg slices N snippets/track -> SQLite + local audio files
  -> web/PWA UI plays snippets -> ❤️ calls Bandcamp's internal wishlist endpoint
```

**Layout:** `backend/app/main.py` is the entire API surface (FastAPI, one file). `backend/app/services/` holds the pipeline logic. `frontend/` is a static PWA (`index.html` + `sw.js` + `manifest.webmanifest`), mounted at `/app`. No frontend build.

**Session model (the core UX):** a `SessionRun` walks releases "one at a time." `POST /sessions/current/next` marks the current release `listened`, trashes its Gmail email, advances the cursor, and refreshes the ready-window. Release `state` flows `queued -> ready -> listened -> deleted` (`error` on failure). Only a sliding **window** of releases (`WINDOW_SIZE = 4` in `ingest.py`) is kept resolved with audio on disk; `ensure_ready_window` / `prune_release_history` continuously top up ahead and clean up behind. `Prelike`-referenced tracks are protected from cleanup.

**Service responsibilities:**
- `ingest.py` — orchestrator. Idempotent and resumable: re-running never re-downloads or re-slices existing files. Owns the window/pruning logic and the audio directory tree (`data/audio/<release_id>/<track_id>/`). Individual release failures are swallowed so one bad email never aborts a session.
- `gmail_client.py` — Gmail OAuth (desktop flow, `gmail.modify` scope), lists release emails via a fixed query (`from:noreply@bandcamp.com subject:"New release from"`), extracts the release URL from the cover link (`utm_source=album_release`), trashes emails.
- `bandcamp.py` — parses `data-tralbum` (tracks with no `mp3-128` are `purchase_only`, no snippets), downloads streams, and implements wishlist "like" against `/collect_item_cb`. The like path is the fragile part: it scrapes a fresh **crumb** (rotating CSRF token), `fan_id`, `band_id`, and `ref_token` per request and retries once on `invalid_crumb`. See spec §15 — the exact endpoint/payload is the outstanding item to confirm via DevTools.
- `snippets.py` — ffmpeg wrapper. Slices with `-ss <start> -t <len> -c copy` (no re-encode). Start positions are spread evenly between `pos_start_pct` and `pos_end_pct` (default 15%–85%; see `config.snippet_start_positions`), clamped so a snippet never runs past the track end.
- `secrets_store.py` — Fernet-encrypted JSON vault at `backend/secrets/`. Key auto-generated at `fernet.key`. Paths are resolved relative to the backend dir, so tools work regardless of the current working directory.
- `bandcamp_setup.py` — Playwright browser login that captures cookies + `fan_id` into the vault.
- `http_util.with_retry` — exponential-backoff decorator used across network calls.

**Data & state:** SQLite at `backend/data/app.db` (auto-created on startup; models in `models.py` via SQLModel). Audio under `backend/data/audio/`. Secrets under `backend/secrets/`. A default `Profile` (id=1) is seeded on startup and holds tunable knobs (`snippet_count` clamped 1–8, `snippet_length_sec` clamped 15–45, `emails_per_session`, `gmail_lookback_days`, `keep_full_track`).

**Graceful degradation:** the app boots and serves the UI with no config. Missing `ffmpeg`, `secrets/credentials.json` (Gmail), or Bandcamp auth each degrade a feature and return an informational `note` rather than erroring — endpoints like `/sessions` and `/like` stay up.

## Conventions

- `main.py` imports services lazily *inside* endpoint functions (avoids importing heavy/optional deps like Google or Playwright at startup). Keep this pattern.
- Endpoints return SQLModel objects or plain dicts directly; there are no separate Pydantic response schemas.
- Audio is served with HTTP Range support (`_range_response` in `main.py`) so mobile browsers can seek — preserve this for `/tracks/{id}/audio`.
