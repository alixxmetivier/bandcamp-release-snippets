"""Ingestion Gmail : OAuth, listing, extraction, corbeille. Cf. spec §3.1/§3.6/§13."""
import base64
import os
import re

from .secrets_store import SECRETS_DIR

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
CREDENTIALS_PATH = str(SECRETS_DIR / "credentials.json")
TOKEN_PATH = str(SECRETS_DIR / "token.json")

BASE_QUERY = 'from:noreply@bandcamp.com subject:"New release from"'

def credentials_state():
    """État de credentials.json : présent et parsable comme client OAuth ? (§13)."""
    import json
    if not os.path.exists(CREDENTIALS_PATH):
        return {"present": False, "valid": False}
    try:
        with open(CREDENTIALS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        valid = isinstance(data, dict) and bool(data.get("installed") or data.get("web"))
        return {"present": True, "valid": valid}
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return {"present": True, "valid": False}

def token_present() -> bool:
    return os.path.exists(TOKEN_PATH)

class GmailAuthError(RuntimeError):
    """Jeton absent, expiré ou révoqué : il faut refaire le consentement."""

# mtime du token.json refusé par Google. Dès que setup_gmail réécrit le fichier, le
# mtime change et le jeton est de nouveau considéré comme utilisable, sans redémarrage.
_rejected_token_mtime = None

def _token_mtime():
    try:
        return os.stat(TOKEN_PATH).st_mtime_ns
    except OSError:
        return None

def token_rejected() -> bool:
    """Vrai si Google a refusé le token.json actuel (constaté au dernier usage)."""
    return _rejected_token_mtime is not None and _rejected_token_mtime == _token_mtime()

_ALBUM_RE = re.compile(r'https?://[^"\'\s<>]+bandcamp\.com/(?:album|track)/[^"\'\s<>]+')
_IMG_RE = re.compile(r'<img[^>]+src="([^"]+bcbits\.com[^"]+)"')

def build_query(lookback_days: int = 30) -> str:
    return f'{BASE_QUERY} newer_than:{lookback_days}d'

def extract_release_url(html: str):
    """Lien de la pochette (utm_source=album_release), pas le 'Buy Link'."""
    urls = _ALBUM_RE.findall(html or "")
    for u in urls:
        if "utm_source=album_release" in u:
            return u.split("?")[0]
    return urls[0].split("?")[0] if urls else None

def extract_cover_url(html: str):
    m = _IMG_RE.search(html or "")
    return m.group(1) if m else None

# --- OAuth desktop (§13) ----------------------------------------------------
def get_service(interactive: bool = False):
    """Service Gmail authentifié. Le consentement navigateur n'est ouvert que si
    `interactive` (setup_gmail) : le serveur, lui, lève GmailAuthError."""
    global _rejected_token_mtime
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    if not creds or not creds.valid:
        refreshed = False
        if creds and creds.refresh_token:
            try:
                creds.refresh(Request())
                refreshed = True
            except RefreshError as e:            # jeton expiré/révoqué (invalid_grant)
                if not interactive:
                    if not e.retryable:
                        _rejected_token_mtime = _token_mtime()
                    raise GmailAuthError("Connexion Gmail expirée ou révoquée") from e
        if not refreshed:
            if not interactive:
                raise GmailAuthError("Gmail non connecté")
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
        os.chmod(TOKEN_PATH, 0o600)
    return build("gmail", "v1", credentials=creds)

def list_release_message_ids(service, lookback_days=30, limit=50):
    ids, page, q = [], None, build_query(lookback_days)
    while len(ids) < limit:
        resp = service.users().messages().list(
            userId="me", q=q, pageToken=page,
            maxResults=min(100, limit - len(ids))).execute()
        ids += [m["id"] for m in resp.get("messages", [])]
        page = resp.get("nextPageToken")
        if not page:
            break
    return ids[:limit]

def _walk_parts(payload):
    if "parts" in payload:
        for p in payload["parts"]:
            yield from _walk_parts(p)
    else:
        yield payload.get("mimeType"), payload.get("body", {}).get("data")

def get_message(service, msg_id):
    msg = service.users().messages().get(userId="me", id=msg_id, format="full").execute()
    headers = {h["name"]: h["value"] for h in msg["payload"].get("headers", [])}
    html = None
    for mime, data in _walk_parts(msg["payload"]):
        if mime == "text/html" and data:
            html = base64.urlsafe_b64decode(data).decode("utf-8", "replace")
            break
    return dict(id=msg_id, subject=headers.get("Subject"), date=headers.get("Date"),
                html=html, release_url=extract_release_url(html or ""),
                cover_url=extract_cover_url(html or ""))

def trash_message(service, msg_id):
    return service.users().messages().trash(userId="me", id=msg_id).execute()
