"""Ingestion : mails Gmail -> file de releases. Cf. spec §3.1 / §13.

Aucun accès à Bandcamp ici : c'est le lecteur intégré, dans le navigateur, qui charge la
musique et fournit la liste des pistes. Idempotent : un mail déjà connu est ignoré."""
import logging
import threading

from sqlmodel import Session, select

from .. import models
from . import gmail_client

logger = logging.getLogger(__name__)

MAX_MAILS = 500

# Un seul run à la fois. Une release est enregistrée dès que son mail est lu : l'UI peut
# démarrer sans attendre la fin.
_lock = threading.Lock()
_running = False

def ingest_running() -> bool:
    return _running

def trigger_ingest():
    """Relève les nouveaux mails en arrière-plan (sans effet si une relève est en cours)."""
    global _running
    creds = gmail_client.credentials_state()
    if not creds["valid"] or not gmail_client.token_present() or gmail_client.token_rejected():
        return
    with _lock:
        if _running:
            return
        _running = True
    threading.Thread(target=_run, name="ingest", daemon=True).start()

def _run():
    global _running
    from ..db import engine
    try:
        with Session(engine) as s:
            pull_new_mails(s, gmail_client.get_service())
    except Exception as e:                       # l'UI reste utilisable avec ce qui est déjà là
        logger.warning("Relève Gmail interrompue : %s", e)
    finally:
        _running = False

def pull_new_mails(session, service) -> int:
    profile = session.get(models.Profile, 1)
    ids = gmail_client.list_release_message_ids(service, profile.gmail_lookback_days, MAX_MAILS)
    known = set(session.exec(select(models.Release.email_message_id)).all())
    added = 0
    for mid in reversed(ids):                    # Gmail liste du plus récent au plus ancien
        if mid in known:
            continue
        msg = gmail_client.get_message(service, mid)
        if not msg["release_url"]:
            logger.warning("Aucune URL de release dans le mail « %s »", msg["subject"])
            continue
        session.add(models.Release(
            email_message_id=mid, url=msg["release_url"], cover_url=msg["cover_url"],
            label=msg["label"], title=msg["title"], artist=msg["artist"],
            received_at=msg["date"]))
        session.commit()
        added += 1
    return added
