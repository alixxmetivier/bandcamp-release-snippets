"""Ingestion d'une session : Gmail -> Bandcamp -> snippets -> DB.
Cf. spec §3.6 / §13 / §14. Idempotent et reprenable."""
import os
from datetime import datetime
from sqlmodel import select

from .. import models
from . import gmail_client, bandcamp, snippets
from .http_util import with_retry

AUDIO_ROOT = "data/audio"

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
            item_id=info["item_id"], item_type=info["item_type"],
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
    ids = gmail_client.list_release_message_ids(service, profile.gmail_lookback_days, limit * 3)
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
