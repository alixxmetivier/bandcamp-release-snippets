"""API FastAPI (API-first, cf. spec §3.4 / §5).
File de releases issue de Gmail, navigation, prélikes et réglages. La musique est jouée par le
lecteur intégré Bandcamp, dans le navigateur : rien n'est téléchargé ici."""
import json
import logging
import os
import threading
from datetime import datetime
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
from sqlmodel import Session, select

from . import models
from .config import DEFAULTS, clamp_count, clamp_length
from .db import get_session, init_db

app = FastAPI(title="Bandcamp Release Snippets")
logger = logging.getLogger(__name__)

# Sérialise corbeille / sortie de corbeille : « Annuler » peut arriver avant la mise à la corbeille.
_mail_lock = threading.Lock()

@app.on_event("startup")
def _startup():
    from .db import engine
    init_db()
    with Session(engine) as s:
        if not s.get(models.Profile, 1):         # profil par défaut
            s.add(models.Profile(id=1, **DEFAULTS))
        # Anciens états liés au téléchargement : ces releases sont écoutables via le lecteur.
        for rel in s.exec(select(models.Release)
                          .where(models.Release.state.in_(["queued", "error"]))).all():
            rel.state = "ready"
            s.add(rel)
        s.commit()

# ---- Aides -----------------------------------------------------------------
def _running_session(s: Session) -> models.SessionRun:
    run = s.exec(select(models.SessionRun)
                 .where(models.SessionRun.status == "running")).first()
    if not run:
        run = models.SessionRun()
        s.add(run); s.commit(); s.refresh(run)
    return run

def _next_release(s: Session, exclude_id: Optional[int] = None):
    """Plus ancienne release à écouter ; celles gardées pour plus tard passent en dernier."""
    stmt = select(models.Release).where(models.Release.state == "ready")
    if exclude_id is not None:
        stmt = stmt.where(models.Release.id != exclude_id)
    return s.exec(stmt.order_by(models.Release.postponed_at.is_not(None),
                                models.Release.postponed_at,
                                models.Release.received_at, models.Release.id)).first()

def _last_listened(s: Session):
    return s.exec(select(models.Release)
                  .where(models.Release.state.in_(["listened", "deleted"]))
                  .where(models.Release.listened_at.is_not(None))
                  .order_by(models.Release.listened_at.desc())).first()

def _preview(rel: Optional[models.Release]) -> Optional[dict]:
    return rel.model_dump(include={"id", "title", "artist", "label", "cover_url"}) if rel else None

def _state(s: Session, run: models.SessionRun) -> dict:
    """État complet de l'écran d'écoute, renvoyé par toutes les routes de navigation."""
    from .services import ingest
    rel = s.get(models.Release, run.current_release_id) if run.current_release_id else None
    if rel is None or rel.state != "ready":      # curseur vide ou périmé
        rel = _next_release(s)
        run.current_release_id = rel.id if rel else None
        s.add(run); s.commit()
    to_listen = s.exec(select(func.count()).select_from(models.Release)
                       .where(models.Release.state == "ready")).one()
    release = rel.model_dump() if rel else None
    if release:                                  # de quoi retrouver une release renommée
        release["known_track_id"] = s.exec(select(models.Track.id).where(
            models.Track.release_id == rel.id)).first()
    return {
        "release": release,
        "to_listen": to_listen,
        "listened": run.processed_count,
        "prev": _preview(_last_listened(s)),     # aperçus affichés de part et d'autre
        "next": _preview(_next_release(s, exclude_id=rel.id) if rel else None),
        "ingesting": ingest.ingest_running(),
        "preliked_track_ids": list(s.exec(select(models.Prelike.track_id)).all()),
    }

def _current_or_409(s: Session, run: models.SessionRun, payload: Optional[dict]):
    """Vérifie que l'UI agit bien sur la release courante (double appui, onglet périmé)."""
    expected = (payload or {}).get("release_id")
    if not run.current_release_id or (expected and expected != run.current_release_id):
        raise HTTPException(409, "La release affichée n'est plus la release courante")
    return s.get(models.Release, run.current_release_id)

def _trash_mail(release_id: int):
    """Tâche de fond : met le mail à la corbeille, sauf si l'utilisateur a annulé entre-temps."""
    from .db import engine
    from .services import gmail_client
    with _mail_lock, Session(engine) as s:
        rel = s.get(models.Release, release_id)
        if not rel or rel.state != "listened":
            return
        try:
            gmail_client.trash_message(gmail_client.get_service(), rel.email_message_id)
        except Exception as e:                   # le mail reste dans la boîte, sans gravité
            logger.warning("Mail non mis à la corbeille : %s", e)
            return
        rel.state = "deleted"
        rel.email_deleted_at = datetime.utcnow()
        s.add(rel); s.commit()

def _restore(s: Session, rel: models.Release) -> Optional[str]:
    """Remet la release en écoute et ressort son mail de la corbeille. Renvoie une note si
    le mail n'a pas pu être récupéré."""
    from .services import gmail_client
    note = None
    with _mail_lock:
        s.refresh(rel)
        run = _running_session(s)
        if rel.state != "ready":
            run.processed_count = max(0, run.processed_count - 1)
        if rel.email_deleted_at:
            try:
                gmail_client.untrash_message(gmail_client.get_service(), rel.email_message_id)
            except Exception as e:
                logger.warning("Mail non ressorti de la corbeille : %s", e)
                note = "Release restaurée, mais son mail n'a pas pu être ressorti de la corbeille."
        rel.state = "ready"
        rel.listened_at = rel.email_deleted_at = rel.postponed_at = None
        run.current_release_id = rel.id
        s.add(rel); s.add(run); s.commit()
    return note

# ---- Réglages --------------------------------------------------------------
@app.get("/profile")
def get_profile(s: Session = Depends(get_session)):
    return s.get(models.Profile, 1)

@app.put("/profile")
def put_profile(patch: dict, s: Session = Depends(get_session)):
    p = s.get(models.Profile, 1)
    if "snippet_count" in patch:
        p.snippet_count = clamp_count(patch["snippet_count"])
    if "snippet_length_sec" in patch:
        p.snippet_length_sec = clamp_length(patch["snippet_length_sec"])
    s.add(p); s.commit(); s.refresh(p)
    return p

# ---- Écoute ----------------------------------------------------------------
@app.post("/sessions")
def start_session(s: Session = Depends(get_session)):
    """Ouvre l'écran d'écoute et relève les nouveaux mails en arrière-plan."""
    from .services import ingest
    ingest.trigger_ingest()
    return _state(s, _running_session(s))

@app.get("/sessions/current")
def current_session(s: Session = Depends(get_session)):
    return _state(s, _running_session(s))

@app.post("/sessions/current/next")
def next_release(tasks: BackgroundTasks, payload: Optional[dict] = None,
                 s: Session = Depends(get_session)):
    """Marque la release courante comme écoutée (mail -> corbeille) et passe à la suivante."""
    run = _running_session(s)
    cur = _current_or_409(s, run, payload)
    cur.state = "listened"
    cur.listened_at = datetime.utcnow()
    cur.postponed_at = None
    run.processed_count += 1
    nxt = _next_release(s, exclude_id=cur.id)
    run.current_release_id = nxt.id if nxt else None
    s.add(cur); s.add(run); s.commit()
    if (payload or {}).get("delete_email", True):
        tasks.add_task(_trash_mail, cur.id)
    return _state(s, run)

@app.post("/sessions/current/later")
def postpone_release(payload: Optional[dict] = None, s: Session = Depends(get_session)):
    """Garde la release pour plus tard : fin de file, mail intact."""
    run = _running_session(s)
    cur = _current_or_409(s, run, payload)
    cur.postponed_at = datetime.utcnow()
    nxt = _next_release(s, exclude_id=cur.id) or cur
    run.current_release_id = nxt.id
    s.add(cur); s.add(run); s.commit()
    return _state(s, run)

@app.post("/sessions/current/prev")
def prev_release(s: Session = Depends(get_session)):
    """Revient à la dernière release écoutée."""
    prev = _last_listened(s)
    if not prev:
        raise HTTPException(404, "Aucune release précédente")
    note = _restore(s, prev)
    return {**_state(s, _running_session(s)), "note": note}

@app.post("/releases/{rid}/restore")
def restore_release(rid: int, s: Session = Depends(get_session)):
    """« Annuler » après « Suivante » ou « Plus tard »."""
    rel = s.get(models.Release, rid)
    if not rel:
        raise HTTPException(404, "Release introuvable")
    note = _restore(s, rel)
    return {**_state(s, _running_session(s)), "note": note}

@app.put("/releases/{rid}/tracks")
def save_tracks(rid: int, payload: dict, s: Session = Depends(get_session)):
    """Enregistre ce que le lecteur affiche : {album: {id, title, artist}, tracks: [...]}."""
    rel = s.get(models.Release, rid)
    tracks = payload.get("tracks") or []
    if not rel:
        raise HTTPException(404, "Release introuvable")
    if not tracks:
        raise HTTPException(400, "tracks requis")
    album = payload.get("album") or {}
    rel.album_id = album.get("id")
    # Une release « /track/ » porte le nom de sa piste, pas celui de l'album parent.
    single = "/track/" in rel.url and len(tracks) == 1
    rel.title = (tracks[0].get("title") if single else album.get("title")) or rel.title
    rel.artist = album.get("artist") or rel.artist
    url = album.get("url") or ""                 # adresse actuelle (elle change si le label renomme)
    kind = "/track/" if "/track/" in rel.url else "/album/"
    if url.startswith("https://") and kind in url:
        rel.url = url.split("?")[0]
    rel.track_ids = json.dumps([int(t["id"]) for t in tracks])
    s.add(rel)
    for t in tracks:
        tr = s.get(models.Track, int(t["id"])) or models.Track(id=int(t["id"]), release_id=rid)
        tr.title = t.get("title")
        tr.duration_sec = t.get("duration")
        tr.purchase_only = not t.get("playable")
        url = t.get("url") or ""
        tr.url = url if url.startswith("https://") else None
        s.add(tr)
    s.commit()
    known = s.exec(select(models.Track).where(models.Track.id.in_([int(t["id"]) for t in tracks]))).all()
    return {"album_only": {t.id: t.album_only for t in known if t.album_only is not None}}

@app.put("/tracks/{tid}/album-only")
def set_album_only(tid: int, payload: dict, s: Session = Depends(get_session)):
    """Bandcamp ne vend pas ce morceau seul (ou si) : décide entre liker le morceau ou l'album."""
    tr = s.get(models.Track, tid)
    if not tr:
        raise HTTPException(404, "Piste inconnue")
    tr.album_only = bool(payload.get("album_only"))
    s.add(tr); s.commit()
    return {"status": "ok"}

# ---- Prélikes --------------------------------------------------------------
@app.get("/prelikes")
def list_prelikes(s: Session = Depends(get_session)):
    from .services import likes
    return likes.grouped_prelikes(s)

@app.post("/prelikes")
def set_prelikes(payload: dict, s: Session = Depends(get_session)):
    """payload : {track_ids: [...], liked: bool}. Renvoie tous les ids prélikés."""
    for tid in dict.fromkeys(int(i) for i in payload.get("track_ids") or []):
        item = s.exec(select(models.Prelike).where(models.Prelike.track_id == tid)).first()
        if payload.get("liked", True):
            if not item:
                if not s.get(models.Track, tid):
                    raise HTTPException(404, f"Piste {tid} inconnue")
                s.add(models.Prelike(track_id=tid))
        elif item:
            s.delete(item)
    s.commit()
    return list(s.exec(select(models.Prelike.track_id)).all())

@app.post("/prelikes/done")
def prelikes_done(payload: dict, s: Session = Depends(get_session)):
    """L'utilisateur a ajouté ces pistes (ou leur album) à sa wishlist sur Bandcamp."""
    for tid in dict.fromkeys(int(i) for i in payload.get("track_ids") or []):
        item = s.exec(select(models.Prelike).where(models.Prelike.track_id == tid)).first()
        if item:
            s.add(models.WishlistAction(track_id=tid, status="done", acted_at=datetime.utcnow()))
            s.delete(item)
    s.commit()
    return {"status": "ok"}

# ---- État Gmail (§13) ------------------------------------------------------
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

# ---- Front -----------------------------------------------------------------
_front = os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
if os.path.isdir(_front):
    app.mount("/app", StaticFiles(directory=_front, html=True), name="front")

@app.get("/", response_class=HTMLResponse)
def root():
    return '<meta http-equiv="refresh" content="0; url=/app/">'
