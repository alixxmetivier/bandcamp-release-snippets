"""Ingestion Gmail : requête, extraction de l'URL de release, mise à la corbeille.
Cf. spec §3.1 / §3.6."""
import re

BASE_QUERY = 'from:noreply@bandcamp.com subject:"New release from"'
_ALBUM_RE = re.compile(r'https?://[^"\'\s<>]+bandcamp\.com/(?:album|track)/[^"\'\s<>]+')

def build_query(lookback_days: int = 30) -> str:
    return f'{BASE_QUERY} newer_than:{lookback_days}d'

def extract_release_url(html: str):
    """Prend le lien de la pochette (utm_source=album_release), pas le 'Buy Link'."""
    urls = _ALBUM_RE.findall(html or "")
    for u in urls:
        if "utm_source=album_release" in u:
            return u.split("?")[0]        # on garde l'URL propre pour le fetch
    return urls[0].split("?")[0] if urls else None

# --- Câblage OAuth (à finaliser en local) -----------------------------------
# from google_auth_oauthlib.flow import InstalledAppFlow
# from googleapiclient.discovery import build
# SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
#
# def get_service(): ...        # OAuth desktop -> token.json
# def list_release_messages(service, query): ...   # users.messages.list
# def get_message_html(service, msg_id): ...       # décoder le body HTML
# def trash_message(service, msg_id):              # users.messages.trash
#     service.users().messages().trash(userId="me", id=msg_id).execute()
