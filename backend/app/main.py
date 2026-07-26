"""API FastAPI (API-first, cf. spec §3.4 / §5).
Ingestion Gmail, lecture/écoute (avec Range), like et profil câblés.
Restent dépendants de la config locale : credentials.json (Gmail) et la capture
de l'endpoint wishlist exact (spec §15)."""
import os
import re
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from .db import init_db, get_session
from . import models
from .config import DEFAULTS, clamp_length

app = FastAPI(title="Bandcamp Release Snippets")

@app.on_event("startup")
def _startup():
    from .db import engine
    init_db()
    with Session(engine) as s:               # profil par défaut
        if not s.get(models.Profile, 1):
            s.add(models.Profile(id=1, **{k: DEFAULTS[k] for k in
                ("snippet_count","snippet_length_sec","emails_per_session",
                 "gmail_lookback_days","keep_full_track")}))
            s.commit()

# ---- Profil ----------------------------------------------------------------
@app.get("/profile")
def get_profile(s: Session = Depends(get_session)):
    return s.get(models.Profile, 1)

@app.put("/profile")
def put_profile(patch: dict, s: Session = Depends(get_session)):
    p = s.get(models.Profile, 1)
    for k, v in patch.items():
        if k == "snippet_length_sec":
            v = clamp_length(v)
        if hasattr(p, k):
            setattr(p, k, v)
    s.add(p); s.commit(); s.refresh(p)
    return p

# ---- Sessions --------------------------------------------------------------
@app.post("/sessions")
def start_session(s: Session = Depends(get_session)):
    """Démarre/reprend une session : pull Gmail -> résolution -> snippets."""
    from .services import ingest, gmail_client
    p = s.get(models.Profile, 1)
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        run = models.SessionRun(target_count=p.emails_per_session)
        s.add(run); s.commit(); s.refresh(run)

    note = None
    if os.path.exists(gmail_client.CREDENTIALS_PATH):
        try:
            svc = gmail_client.get_service()
            ingest.pull_session(s, svc, p.emails_per_session)
        except Exception as e:                       # résilience : session partielle
            note = f"ingestion interrompue: {e}"
    else:
        note = "Gmail non configuré (secrets/credentials.json manquant) — cf. spec §13"

    if not run.current_release_id:                   # positionne le curseur
        nxt = s.exec(select(models.Release)
                     .where(models.Release.state == "ready")
                     .order_by(models.Release.received_at)).first()
        run.current_release_id = nxt.id if nxt else None
        s.add(run); s.commit()
    return {"session": run, "note": note}

@app.get("/sessions/current")
def current_session(s: Session = Depends(get_session)):
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        return {"status": "idle"}
    release = s.get(models.Release, run.current_release_id) if run.current_release_id else None
    return {"session": run, "current_release": release}

@app.post("/sessions/current/next")
def next_release(s: Session = Depends(get_session)):
    """Valide la release courante (listened -> corbeille) et renvoie la suivante."""
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        raise HTTPException(404, "no active session")
    if run.current_release_id:
        cur = s.get(models.Release, run.current_release_id)
        if cur:
            from datetime import datetime
            cur.state = "listened"
            cur.listened_at = datetime.utcnow()
            run.processed_count += 1
            try:                                     # corbeille du mail (§13/§3.6)
                from .services import gmail_client
                if os.path.exists(gmail_client.TOKEN_PATH):
                    gmail_client.trash_message(gmail_client.get_service(),
                                               cur.email_message_id)
                    cur.state = "deleted"
                    cur.email_deleted_at = datetime.utcnow()
            except Exception:
                pass                                 # on n'échoue pas la navigation
            s.add(cur)
    nxt = s.exec(select(models.Release)
                 .where(models.Release.state == "ready")
                 .order_by(models.Release.received_at)).first()
    run.current_release_id = nxt.id if nxt else None
    if not nxt:
        run.status = "done"
    s.add(run); s.commit()
    return {"current_release": nxt, "processed": run.processed_count}

# ---- Releases & audio ------------------------------------------------------
@app.get("/releases")
def list_releases(s: Session = Depends(get_session)):
    return s.exec(select(models.Release)
                  .where(models.Release.state.in_(["queued", "ready"]))).all()

@app.get("/releases/{rid}/tracks")
def release_tracks(rid: int, s: Session = Depends(get_session)):
    tracks = s.exec(select(models.Track).where(models.Track.release_id == rid)).all()
    out = []
    for t in tracks:
        snips = s.exec(select(models.Snippet)
                       .where(models.Snippet.track_id == t.id)
                       .order_by(models.Snippet.index)).all()
        d = t.dict(); d["snippets"] = [sn.dict() for sn in snips]
        out.append(d)
    return out

@app.get("/snippets/{sid}/audio")
def snippet_audio(sid: int, s: Session = Depends(get_session)):
    snip = s.get(models.Snippet, sid)
    if not snip or not os.path.exists(snip.file_path):
        raise HTTPException(404, "snippet not found")
    return FileResponse(snip.file_path, media_type="audio/mpeg")

def _range_response(path: str, request: Request):
    """Sert un fichier en supportant l'en-tête Range (seek audio). Cf. spec §19."""
    size = os.path.getsize(path)
    rng = request.headers.get("range")
    if not rng:
        return FileResponse(path, media_type="audio/mpeg")
    m = re.match(r"bytes=(\d+)-(\d*)", rng)
    if not m:
        return FileResponse(path, media_type="audio/mpeg")
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else size - 1
    end = min(end, size - 1)
    length = end - start + 1

    def body():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {"Content-Range": f"bytes {start}-{end}/{size}",
               "Accept-Ranges": "bytes", "Content-Length": str(length)}
    return StreamingResponse(body(), status_code=206,
                             media_type="audio/mpeg", headers=headers)

@app.get("/tracks/{tid}/audio")
def track_audio(tid: int, request: Request, s: Session = Depends(get_session)):
    t = s.get(models.Track, tid)
    if not t or not t.full_file_path or not os.path.exists(t.full_file_path):
        raise HTTPException(404, "track audio not found")
    return _range_response(t.full_file_path, request)

# ---- Like (wishlist) -------------------------------------------------------
@app.post("/like")
def like(payload: dict, s: Session = Depends(get_session)):
    """payload: {item_id, item_type}. Appelle la wishlist si l'auth Bandcamp existe."""
    from datetime import datetime
    from .services import bandcamp
    act = models.WishlistAction(track_id=payload.get("item_id"), status="pending")
    s.add(act); s.commit(); s.refresh(act)
    try:
        bandcamp.wishlist_add(payload.get("item_id"), payload.get("item_type", "t"))
        act.status = "done"; act.acted_at = datetime.utcnow()
        s.add(act); s.commit()
        return {"status": "done", "action_id": act.id}
    except Exception as e:
        act.status = "error"; act.error_msg = str(e)
        s.add(act); s.commit()
        return {"status": "pending", "action_id": act.id,
                "note": "auth/endpoint wishlist à finaliser (spec §15)", "detail": str(e)}

# ---- Setup auth Bandcamp (§15) ---------------------------------------------
@app.get("/setup/bandcamp/status")
def setup_status():
    from .services.secrets_store import load_json
    auth = load_json("bandcamp_auth.enc")
    return {"configured": bool(auth),
            "fan_id": auth.get("fan_id") if auth else None}

@app.post("/setup/bandcamp")
def setup_bandcamp():
    """Ouvre un navigateur sur la machine hôte pour se connecter à Bandcamp, puis
    sauvegarde l'auth chiffrée. À lancer depuis le PC (nécessite un affichage).
    Alternative en ligne de commande : `python setup_bandcamp.py`."""
    from .services import bandcamp_setup
    try:
        return {"status": "ok", **bandcamp_setup.capture_auth()}
    except Exception as e:
        raise HTTPException(400, str(e))

# ---- Front -----------------------------------------------------------------
_here = os.path.dirname(__file__)
_front = os.path.join(_here, "..", "..", "frontend")
if os.path.isdir(_front):
    app.mount("/app", StaticFiles(directory=_front, html=True), name="front")

@app.get("/", response_class=HTMLResponse)
def root():
    return '<meta http-equiv="refresh" content="0; url=/app/">'
