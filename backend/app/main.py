"""API FastAPI (API-first, cf. spec §3.4 / §5).
Les routes lecture/écoute/wishlist/profil sont câblées ; l'ingestion Gmail live
et l'endpoint wishlist restent des TODO (dépendent d'OAuth / capture réseau)."""
import os
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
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
    """Démarre/reprend une session. TODO: brancher l'ingestion Gmail réelle."""
    p = s.get(models.Profile, 1)
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        run = models.SessionRun(target_count=p.emails_per_session)
        s.add(run); s.commit(); s.refresh(run)
    return run  # ingestion Gmail -> voir services.gmail_client (TODO OAuth)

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
            cur.state = "listened"
            s.add(cur)
            run.processed_count += 1
            # TODO: gmail_client.trash_message(service, cur.email_message_id)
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

@app.get("/tracks/{tid}/audio")
def track_audio(tid: int, s: Session = Depends(get_session)):
    t = s.get(models.Track, tid)
    if not t or not t.full_file_path or not os.path.exists(t.full_file_path):
        raise HTTPException(404, "track audio not found")
    # NOTE: FileResponse gère l'en-tête Accept-Ranges pour le seek.
    return FileResponse(t.full_file_path, media_type="audio/mpeg")

# ---- Like (wishlist) -------------------------------------------------------
@app.post("/like")
def like(payload: dict, s: Session = Depends(get_session)):
    """payload: {item_id, item_type}. TODO: brancher services.bandcamp.wishlist_add."""
    act = models.WishlistAction(track_id=payload.get("item_id"), status="pending")
    s.add(act); s.commit(); s.refresh(act)
    return {"status": "pending", "note": "endpoint wishlist à capturer (spec §3.5)",
            "action_id": act.id}

# ---- Front -----------------------------------------------------------------
_here = os.path.dirname(__file__)
_front = os.path.join(_here, "..", "..", "frontend")
if os.path.isdir(_front):
    app.mount("/app", StaticFiles(directory=_front, html=True), name="front")

@app.get("/", response_class=HTMLResponse)
def root():
    return '<meta http-equiv="refresh" content="0; url=/app/">'
