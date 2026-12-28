"""Ingestion d'une session : Gmail -> Bandcamp -> snippets -> DB.
Cf. spec §3.6 / §13 / §14. Idempotent et reprenable."""
import os
import shutil
import logging
import threading
from datetime import datetime
from typing import Optional, Set
from sqlmodel import select

from .. import models
from . import gmail_client, bandcamp, snippets
from .http_util import with_retry

logger = logging.getLogger(__name__)

AUDIO_ROOT = "data/audio"
READY_AHEAD = 3               # albums prêts à écouter APRÈS le courant
WINDOW_SIZE = READY_AHEAD + 1 # cible de releases "ready" : le courant + READY_AHEAD
HISTORY_SIZE = 10             # albums déjà écoutés gardés sur disque avant nettoyage

# --- Ingestion en tâche de fond (non bloquante pour l'UI) -------------------
# Un seul run à la fois ; si un déclenchement arrive pendant qu'un run tourne,
# on relance un cycle à la fin (single-flight + rerun) pour rattraper la fenêtre.
_ingest_lock = threading.Lock()
_ingest_running = False
_ingest_rerun = False

def ingest_running() -> bool:
    return _ingest_running

def trigger_ingest():
    """Lance (ou re-planifie) un remplissage de la fenêtre en arrière-plan."""
    global _ingest_running, _ingest_rerun
    with _ingest_lock:
        if _ingest_running:
            _ingest_rerun = True
            return
        _ingest_running = True
    threading.Thread(target=_ingest_loop, name="ingest", daemon=True).start()

def _service_or_none():
    """Service Gmail si tout est prêt (ffmpeg + credentials + token), sinon None."""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return None
    st = gmail_client.credentials_state()
    if not (st["present"] and st["valid"] and gmail_client.token_present()):
        return None
    try:
        return gmail_client.get_service()
    except Exception as e:
        logger.warning("Gmail indisponible pour l'ingestion de fond: %s", e)
        return None

def _set_cursor_if_empty(session):
    """Positionne le curseur de la session courante sur la 1re release prête si vide."""
    run = session.exec(select(models.SessionRun)
                       .where(models.SessionRun.status == "running")).first()
    if run and not run.current_release_id:
        nxt = _next_ready_ordered(session)
        if nxt:
            run.current_release_id = nxt.id
            session.add(run); session.commit()

def _next_ready_ordered(session):
    return session.exec(select(models.Release)
                        .where(models.Release.state == "ready")
                        .order_by(models.Release.received_at)).first()

def _ingest_loop():
    global _ingest_running, _ingest_rerun
    from ..db import engine
    from sqlmodel import Session
    try:
        while True:
            try:
                svc = _service_or_none()
                with Session(engine) as s:
                    ensure_ready_window(s, svc)
                    _set_cursor_if_empty(s)
            except Exception as e:               # un cycle en échec ne tue pas le worker
                logger.warning("ingestion en tâche de fond: %s", e)
            with _ingest_lock:
                if _ingest_rerun:
                    _ingest_rerun = False
                    continue
                _ingest_running = False
                return
    finally:                                     # garde-fou : jamais bloqué sur "running"
        with _ingest_lock:
            _ingest_running = False
            _ingest_rerun = False

def _track_dir(release_id: int, track_id: int) -> str:
    return os.path.join(AUDIO_ROOT, str(release_id), str(track_id))

def _delete_file(path: Optional[str]):
    if path and os.path.exists(path):
        os.remove(path)

def _cleanup_empty_dirs(path: str):
    cur = os.path.abspath(path)
    root = os.path.abspath(AUDIO_ROOT)
    while cur.startswith(root) and cur != root:
        if os.path.isdir(cur) and not os.listdir(cur):
            os.rmdir(cur)
            cur = os.path.dirname(cur)
            continue
        break

def _clear_track_snippets(session, track_id: int):
    snips = session.exec(select(models.Snippet)
                        .where(models.Snippet.track_id == track_id)).all()
    for sn in snips:
        _delete_file(sn.file_path)
        session.delete(sn)

def _ensure_full_track(session, track):
    if track.full_file_path and os.path.exists(track.full_file_path):
        return track.full_file_path
    if not track.stream_url:
        return None
    full = bandcamp.download_track(track.stream_url,
                                   os.path.join(_track_dir(track.release_id, track.id), "full.mp3"))
    track.full_file_path = full
    session.merge(track)
    return full

def regenerate_track_snippets(session, track, profile):
    _clear_track_snippets(session, track.id)
    if track.purchase_only or not track.stream_url:
        session.merge(track)
        return
    full = _ensure_full_track(session, track)
    if not full:
        session.merge(track)
        return
    dur = track.duration_sec or snippets.probe_duration(full)
    for sn in snippets.make_snippets(full, _track_dir(track.release_id, track.id), dur,
                                     profile.snippet_count, profile.snippet_length_sec):
        session.add(models.Snippet(track_id=track.id, index=sn["index"],
                    start_sec=sn["start_sec"], length_sec=sn["length_sec"],
                    file_path=sn["file_path"]))
    session.merge(track)

def rebuild_loaded_snippets(session, current_release_id: Optional[int] = None):
    profile = session.get(models.Profile, 1)
    keep_ids = set()
    if current_release_id:
        keep_ids.add(current_release_id)
    prev = latest_previous_release(session)
    if prev:
        keep_ids.add(prev.id)
    ready_ids = session.exec(select(models.Release.id)
               .where(models.Release.state == "ready")
               .order_by(models.Release.received_at)).all()
    keep_ids.update(ready_ids[:WINDOW_SIZE])
    for rid in sorted(keep_ids):
        tracks = session.exec(select(models.Track).where(models.Track.release_id == rid)).all()
        for track in tracks:
            regenerate_track_snippets(session, track, profile)
    session.commit()

def cleanup_release_local_data(session, release_id: int, protected_track_ids: Optional[Set[int]] = None):
    protected_track_ids = protected_track_ids or set()
    tracks = session.exec(select(models.Track).where(models.Track.release_id == release_id)).all()
    for track in tracks:
        _clear_track_snippets(session, track.id)
        if track.id not in protected_track_ids:
            _delete_file(track.full_file_path)
            if track.full_file_path:
                _cleanup_empty_dirs(os.path.dirname(track.full_file_path))
            track.full_file_path = None
        session.merge(track)
    release_dir = os.path.join(AUDIO_ROOT, str(release_id))
    if os.path.isdir(release_dir) and not os.listdir(release_dir):
        shutil.rmtree(release_dir, ignore_errors=True)
    session.commit()

def release_has_audio(session, release_id: int) -> bool:
    """Vrai si la release a de quoi être écoutée sur disque (ou n'a que des pistes
    « achat uniquement », donc rien à télécharger)."""
    tracks = session.exec(select(models.Track)
                          .where(models.Track.release_id == release_id)).all()
    streamable = [t for t in tracks if not t.purchase_only]
    if not streamable:
        return bool(tracks)
    for t in streamable:
        if t.full_file_path and os.path.exists(t.full_file_path):
            return True
        paths = session.exec(select(models.Snippet.file_path)
                             .where(models.Snippet.track_id == t.id)).all()
        if any(os.path.exists(p) for p in paths):
            return True
    return False

def requeue_silent_releases(session) -> int:
    """Remet en file les releases `ready` dont l'audio a disparu du disque : sinon elles
    occupent la fenêtre sans être écoutables et bloquent le chargement des suivantes."""
    silent = [r for r in session.exec(select(models.Release)
                                      .where(models.Release.state == "ready")).all()
              if not release_has_audio(session, r.id)]
    if not silent:
        return 0
    ids = {r.id for r in silent}
    for rel in silent:
        for t in session.exec(select(models.Track)
                              .where(models.Track.release_id == rel.id)).all():
            _clear_track_snippets(session, t.id)   # sinon la découpe serait sautée
        rel.state = "queued"
        session.add(rel)
    session.flush()
    for run in session.exec(select(models.SessionRun)
                            .where(models.SessionRun.status == "running")).all():
        if run.current_release_id in ids:
            nxt = _next_ready_ordered(session)
            run.current_release_id = nxt.id if nxt else None
            session.add(run)
    session.commit()
    logger.info("%d release(s) sans audio remise(s) en file", len(ids))
    return len(ids)

def latest_previous_release(session):
    """Dernière release écoutée encore écoutable (celles nettoyées du disque sont ignorées)."""
    releases = session.exec(select(models.Release)
                           .where(models.Release.state.in_(["listened", "deleted"]))
                           .order_by(models.Release.listened_at.desc(),
                                     models.Release.email_deleted_at.desc(),
                                     models.Release.received_at.desc())).all()
    return next((r for r in releases if release_has_audio(session, r.id)), None)

def prune_release_history(session):
    # Garde les HISTORY_SIZE albums écoutés les plus récents sur disque (retour arrière
    # possible via « précédente »), et ne nettoie que les plus anciens.
    protected_track_ids = {
        row[0] for row in session.exec(select(models.Prelike.track_id)).all()
    }
    past = session.exec(select(models.Release)
                        .where(models.Release.state.in_(["listened", "deleted"]))
                        .order_by(models.Release.listened_at.desc(),
                                  models.Release.email_deleted_at.desc(),
                                  models.Release.received_at.desc())).all()
    for rel in past[HISTORY_SIZE:]:
        cleanup_release_local_data(session, rel.id, protected_track_ids)

def ensure_ready_window(session, service=None):
    prune_release_history(session)
    requeue_silent_releases(session)
    desired_ready = WINDOW_SIZE                   # le courant (ready) + READY_AHEAD après
    ready_count = session.exec(select(models.Release)
                               .where(models.Release.state == "ready")).all()
    ready_count = len(ready_count)
    if ready_count >= desired_ready:
        return ready_count
    needed = desired_ready - ready_count
    retried = retry_pending_releases(session, needed)
    ready_count = len(session.exec(select(models.Release)
                                   .where(models.Release.state == "ready")).all())
    needed = desired_ready - ready_count
    if needed > 0 and service is not None:
        pull_session(session, service, needed)
    return len(session.exec(select(models.Release)
                            .where(models.Release.state == "ready")).all())

@with_retry(tries=3)
def _resolve_and_store(session, release):
    info = bandcamp.fetch_release(release.url)
    if not info:
        release.state = "error"
        session.add(release); session.commit()
        return
    profile = session.get(models.Profile, 1)
    release.artist = info["artist"]
    release.title = release.title or info["title"]
    session.add(release); session.commit(); session.refresh(release)

    for t in info["tracks"]:
        tr = models.Track(
            id=t["track_id"], release_id=release.id, title=t["title"],
            stream_url=t["stream_url"], duration_sec=t["duration_sec"],
            item_id=t["item_id"], item_type=t["item_type"],
            purchase_only=t["purchase_only"],
        )
        tr = session.merge(tr)
        if t["purchase_only"] or not t["stream_url"]:
            continue
        d = os.path.join(AUDIO_ROOT, str(release.id), str(t["track_id"]))
        full = bandcamp.download_track(t["stream_url"], os.path.join(d, "full.mp3"))
        dur = t["duration_sec"] or snippets.probe_duration(full)
        tr.full_file_path = full
        session.merge(tr)
        # découpe (idempotence : on ne recrée pas si déjà présent)
        existing = session.exec(select(models.Snippet)
                                .where(models.Snippet.track_id == t["track_id"])).first()
        if not existing:
            for s in snippets.make_snippets(full, d, dur,
                                            profile.snippet_count,
                                            profile.snippet_length_sec):
                session.add(models.Snippet(track_id=t["track_id"], index=s["index"],
                            start_sec=s["start_sec"], length_sec=s["length_sec"],
                            file_path=s["file_path"]))
        if not profile.keep_full_track:
            try:
                os.remove(full)
            except OSError:
                pass
            tr.full_file_path = None
            session.merge(tr)
    release.state = "ready"
    session.merge(release); session.commit()

def pull_session(session, service, limit: int) -> int:
    """Récupère jusqu'à `limit` mails NON traités, résout et prépare les snippets."""
    profile = session.get(models.Profile, 1)
    ids = gmail_client.list_release_message_ids(service, profile.gmail_lookback_days,
                                                max(limit * 10, 40))
    processed = 0
    for mid in ids:
        if processed >= limit:
            break
        if session.exec(select(models.Release)
                        .where(models.Release.email_message_id == mid)).first():
            continue
        msg = gmail_client.get_message(service, mid)
        if not msg["release_url"]:
            continue
        rel = models.Release(email_message_id=mid, url=msg["release_url"],
                             cover_url=msg["cover_url"], received_at=datetime.utcnow(),
                             state="queued")
        session.add(rel); session.commit(); session.refresh(rel)
        try:
            _resolve_and_store(session, rel)
        except Exception as e:  # résilience : une release en échec ne bloque pas la session
            rel.state = "error"
            session.add(rel); session.commit()
        processed += 1
    return processed

def retry_pending_releases(session, limit: int) -> int:
    """Retente les releases déjà en file (`queued`/`error`) avant de lire Gmail."""
    pending = session.exec(select(models.Release)
                           .where(models.Release.state.in_(["queued", "error"]))
                           .order_by(models.Release.received_at)).all()
    processed = 0
    for rel in pending:
        if processed >= limit:
            break
        try:
            _resolve_and_store(session, rel)
        except Exception:
            rel.state = "error"
            session.add(rel); session.commit()
        processed += 1
    return processed
