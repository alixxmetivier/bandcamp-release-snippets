"""API FastAPI (API-first, cf. spec §3.4 / §5).
Ingestion Gmail, lecture/écoute (avec Range), like et profil câblés.
Restent dépendants de la config locale : credentials.json (Gmail) et la capture
de l'endpoint wishlist exact (spec §15)."""
import os
import re
import shutil
import logging
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from .db import init_db, get_session
from . import models
from .config import DEFAULTS, clamp_count, clamp_length

app = FastAPI(title="Bandcamp Release Snippets")
logger = logging.getLogger(__name__)

def _next_ready_release(s: Session, exclude_id: Optional[int] = None):
    stmt = select(models.Release).where(models.Release.state == "ready")
    if exclude_id is not None:
        stmt = stmt.where(models.Release.id != exclude_id)
    return s.exec(stmt.order_by(models.Release.received_at)).first()

def _track_payload(s: Session, track: models.Track):
    snips = s.exec(select(models.Snippet)
                   .where(models.Snippet.track_id == track.id)
                   .order_by(models.Snippet.index)).all()
    data = track.dict()
    data["snippets"] = [sn.dict() for sn in snips]
    return data

def _prelike_payload(s: Session, prelike: models.Prelike):
    track = s.get(models.Track, prelike.track_id)
    if not track:
        return None
    release = s.get(models.Release, track.release_id)
    return {
        "id": prelike.id,
        "track_id": prelike.track_id,
        "added_at": prelike.added_at,
        "track": track.dict(),
        "release": release.dict() if release else None,
    }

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
        from .services import ingest             # répare les `ready` sans audio
        ingest.requeue_silent_releases(s)

# ---- Profil ----------------------------------------------------------------
@app.get("/profile")
def get_profile(s: Session = Depends(get_session)):
    return s.get(models.Profile, 1)

@app.put("/profile")
def put_profile(patch: dict, s: Session = Depends(get_session)):
    p = s.get(models.Profile, 1)
    for k, v in patch.items():
        if k == "snippet_count":
            v = clamp_count(v)
        if k == "snippet_length_sec":
            v = clamp_length(v)
        if hasattr(p, k):
            setattr(p, k, v)
    s.add(p); s.commit(); s.refresh(p)
    return p

@app.post("/profile/rebuild-snippets")
def rebuild_profile_snippets(s: Session = Depends(get_session)):
    from .services import ingest
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status.in_(["running", "done"]))).first()
    ingest.rebuild_loaded_snippets(s, run.current_release_id if run else None)
    return {"status": "done"}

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
    ffmpeg_ok = shutil.which("ffmpeg") and shutil.which("ffprobe")
    creds = gmail_client.credentials_state()
    if not ffmpeg_ok:
        note = "ffmpeg/ffprobe manquants — installe-les pour générer les snippets et préparer les releases"
    elif not creds["present"]:
        note = "Gmail non configuré (secrets/credentials.json manquant) — cf. spec §13"
    elif not creds["valid"]:
        note = "credentials.json illisible — re-télécharge le client OAuth Desktop (fichier brut, non modifié)"
    elif not gmail_client.token_present():
        note = "Gmail pas encore connecté — lance `.\\setup_gmail.ps1` depuis backend/ pour autoriser l'accès"
    elif gmail_client.token_rejected():
        note = "Connexion Gmail expirée — relance `.\\setup_gmail.ps1` depuis backend/"

    if not run.current_release_id:                   # curseur sur une release déjà prête
        nxt = _next_ready_release(s)
        run.current_release_id = nxt.id if nxt else None
        s.add(run); s.commit()

    ingest.trigger_ingest()                          # remplissage de la fenêtre en tâche de fond
    return {"session": run, "note": note, "ingesting": ingest.ingest_running()}

@app.get("/sessions/current")
def current_session(s: Session = Depends(get_session)):
    from .services import ingest
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        return {"status": "idle", "ingesting": ingest.ingest_running()}
    release = s.get(models.Release, run.current_release_id) if run.current_release_id else None
    loaded = len(s.exec(select(models.Release)
                        .where(models.Release.state.in_(["queued", "ready"]))).all())
    return {"session": run, "current_release": release,
            "ingesting": ingest.ingest_running(), "loaded_count": loaded}

@app.post("/sessions/current/next")
def next_release(payload: Optional[dict] = None, s: Session = Depends(get_session)):
    """Valide la release courante (listened -> corbeille) et renvoie la suivante."""
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        raise HTTPException(404, "no active session")
    delete_email = True if payload is None else payload.get("delete_email", True)
    if run.current_release_id:
        cur = s.get(models.Release, run.current_release_id)
        if cur:
            from datetime import datetime
            cur.state = "listened"
            cur.listened_at = datetime.utcnow()
            run.processed_count += 1
            if delete_email:
                try:                                 # corbeille du mail (§13/§3.6)
                    from .services import gmail_client
                    if os.path.exists(gmail_client.TOKEN_PATH):
                        gmail_client.trash_message(gmail_client.get_service(),
                                                   cur.email_message_id)
                        cur.state = "deleted"
                        cur.email_deleted_at = datetime.utcnow()
                except Exception:
                    pass                             # on n'échoue pas la navigation
            s.add(cur)
    # Avance instantanément vers la prochaine release DÉJÀ prête (dans la fenêtre) ;
    # le rechargement de la fenêtre se fait ensuite en tâche de fond (non bloquant).
    nxt = _next_ready_release(s, exclude_id=cur.id if run.current_release_id else None)
    run.current_release_id = nxt.id if nxt else None
    s.add(run); s.commit()
    from .services import ingest
    ingest.trigger_ingest()
    return {"current_release": nxt, "processed": run.processed_count,
            "ingesting": ingest.ingest_running()}

@app.post("/sessions/current/prev")
def prev_release(s: Session = Depends(get_session)):
    """Revient à la release précédente déjà écoutée/sautée."""
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status.in_(["running", "done"]))).first()
    if not run:
        raise HTTPException(404, "no active session")
    from .services import ingest
    prev = ingest.latest_previous_release(s)
    if not prev:
        raise HTTPException(404, "no previous release")
    prev.state = "ready"
    prev.listened_at = None
    prev.email_deleted_at = None
    run.current_release_id = prev.id
    run.status = "running"
    if run.processed_count > 0:
        run.processed_count -= 1
    s.add(prev); s.add(run); s.commit()
    return {"current_release": prev, "processed": run.processed_count}

# ---- Releases & audio ------------------------------------------------------
@app.get("/releases")
def list_releases(s: Session = Depends(get_session)):
    return s.exec(select(models.Release)
                  .where(models.Release.state.in_(["queued", "ready"]))).all()

@app.get("/releases/{rid}/tracks")
def release_tracks(rid: int, s: Session = Depends(get_session)):
    tracks = s.exec(select(models.Track).where(models.Track.release_id == rid)).all()
    return [_track_payload(s, t) for t in tracks]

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
    """payload: {item_id, item_type, track_id?, release_url?}."""
    from datetime import datetime
    from .services import bandcamp
    act = models.WishlistAction(track_id=payload.get("track_id") or payload.get("item_id"),
                                status="pending")
    s.add(act); s.commit(); s.refresh(act)
    try:
        bandcamp.wishlist_add(payload.get("item_id"), payload.get("item_type", "track"),
                              release_url=payload.get("release_url"),
                              track_id=payload.get("track_id"))
        act.status = "done"; act.acted_at = datetime.utcnow()
        s.add(act); s.commit()
        return {"status": "done", "action_id": act.id}
    except Exception as e:
        act.status = "error"; act.error_msg = str(e)
        s.add(act); s.commit()
        return {"status": "pending", "action_id": act.id,
                "note": "auth/endpoint wishlist à finaliser (spec §15)", "detail": str(e)}

# ---- Prelikes ---------------------------------------------------------------
@app.get("/prelikes")
def list_prelikes(s: Session = Depends(get_session)):
    items = s.exec(select(models.Prelike).order_by(models.Prelike.added_at.desc())).all()
    return [p for p in (_prelike_payload(s, item) for item in items) if p]

@app.post("/prelikes")
def add_prelike(payload: dict, s: Session = Depends(get_session)):
    track_id = payload.get("track_id")
    if not track_id:
        raise HTTPException(400, "track_id required")
    track = s.get(models.Track, int(track_id))
    if not track:
        raise HTTPException(404, "track not found")
    existing = s.exec(select(models.Prelike)
                      .where(models.Prelike.track_id == int(track_id))).first()
    if existing:
        return {"status": "exists", "prelike": _prelike_payload(s, existing)}
    item = models.Prelike(track_id=int(track_id))
    s.add(item); s.commit(); s.refresh(item)
    return {"status": "queued", "prelike": _prelike_payload(s, item)}

@app.delete("/prelikes/{prelike_id}")
def remove_prelike(prelike_id: int, s: Session = Depends(get_session)):
    item = s.get(models.Prelike, prelike_id)
    if not item:
        raise HTTPException(404, "prelike not found")
    s.delete(item); s.commit()
    return {"status": "removed"}

@app.post("/prelikes/{prelike_id}/like")
def like_prelike(prelike_id: int, s: Session = Depends(get_session)):
    from datetime import datetime
    from .services import bandcamp
    item = s.get(models.Prelike, prelike_id)
    if not item:
        raise HTTPException(404, "prelike not found")
    track = s.get(models.Track, item.track_id)
    if not track:
        raise HTTPException(404, "track not found")
    release = s.get(models.Release, track.release_id)
    act = models.WishlistAction(track_id=track.id, status="pending")
    s.add(act); s.commit(); s.refresh(act)
    try:
        logger.info("Processing prelike like for track_id=%s release_id=%s",
                    track.id, track.release_id)
        bandcamp.wishlist_add(track.item_id or track.id, track.item_type or "track",
                              release_url=release.url if release else None,
                              track_id=track.id)
        act.status = "done"; act.acted_at = datetime.utcnow()
        s.add(act)
        s.delete(item)
        s.commit()
        return {"status": "done", "action_id": act.id}
    except Exception as e:
        logger.warning("Prelike like failed for track_id=%s: %s", track.id, e)
        act.status = "error"; act.error_msg = str(e)
        s.add(act); s.commit()
        return {"status": "pending", "action_id": act.id,
                "note": "auth/endpoint wishlist à finaliser (spec §15)", "detail": str(e)}

# ---- Setup auth Gmail (§13) ------------------------------------------------
@app.get("/setup/gmail/status")
def gmail_status():
    from .services import gmail_client
    creds = gmail_client.credentials_state()
    token = gmail_client.token_present()
    rejected = gmail_client.token_rejected()
    return {"credentials_present": creds["present"],
            "credentials_valid": creds["valid"],
            "token_present": token,
            "token_rejected": rejected,
            "configured": creds["present"] and creds["valid"] and token and not rejected}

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
