"""Résolution page release + téléchargement + wishlist. Cf. spec §3.2/§14/§15."""
from __future__ import annotations   # annotations lazy -> compatible Python 3.9
import json
import logging
import os
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from .http_util import with_retry

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")
logger = logging.getLogger(__name__)

def normalize_item_type(item_type: str | None) -> str:
    item_type = (item_type or "").strip().lower()
    if item_type in ("t", "track"):
        return "track"
    return "album"

# --- parsing (implémenté & testé) -------------------------------------------
def parse_tralbum(html: str):
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", attrs={"data-tralbum": True})
    if not tag:
        return None
    data = json.loads(tag["data-tralbum"])
    current = data.get("current") or {}
    tracks = []
    for t in data.get("trackinfo", []):
        f = t.get("file") or {}
        mp3 = f.get("mp3-128")
        track_id = t.get("track_id") or t.get("id")
        tracks.append(dict(
            track_id=track_id,
            title=t.get("title"),
            stream_url=mp3,
            duration_sec=t.get("duration"),
            item_id=track_id,
            item_type="track",
            purchase_only=mp3 is None,
        ))
    return dict(
        artist=data.get("artist"),
        title=current.get("title"),
        item_id=data.get("id"),
        item_type=normalize_item_type(data.get("item_type")),
        band_id=data.get("band_id"),
        tracks=tracks,
    )

# --- fetch & download (§14) -------------------------------------------------
@with_retry(tries=3)
def fetch_release(url: str):
    import httpx
    r = httpx.get(url, headers={"User-Agent": UA, "Accept-Language": "en"},
                  timeout=20, follow_redirects=True)
    r.raise_for_status()
    return parse_tralbum(r.text)

@with_retry(tries=2)
def fetch_page(url: str):
    import httpx
    r = httpx.get(url, headers={"User-Agent": UA, "Accept-Language": "en"},
                  timeout=20, follow_redirects=True)
    r.raise_for_status()
    return r.text

@with_retry(tries=3)
def download_track(stream_url: str, dst: str) -> str:
    import httpx
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return dst  # idempotent
    with httpx.stream("GET", stream_url, headers={"User-Agent": UA},
                      timeout=60, follow_redirects=True) as r:
        r.raise_for_status()
        with open(dst, "wb") as f:
            for chunk in r.iter_bytes(65536):
                f.write(chunk)
    return dst

# --- data-blob (fan_id / crumb) ---------------------------------------------
def extract_data_blob(html: str) -> dict:
    """Lit le JSON de #pagedata[data-blob] d'une page Bandcamp."""
    soup = BeautifulSoup(html, "html.parser")
    el = soup.find(id="pagedata")
    if not el or not el.get("data-blob"):
        return {}
    return json.loads(el["data-blob"])

def extract_referrer_token(html: str):
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", attrs={"data-referrer-token": True})
    if not tag:
        return None
    token = (tag.get("data-referrer-token") or "").strip()
    token = token.strip('"')
    if not token or token.lower() == "null":
        return None
    return token

def extract_crumbs(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    el = soup.find(attrs={"data-crumbs": True})
    if not el:
        return {}
    raw = el.get("data-crumbs")
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}

def fan_id_from_blob(blob: dict):
    fd = blob.get("fan_data") or {}
    if fd.get("fan_id"):
        return fd["fan_id"]
    ftd = blob.get("fan_tralbum_data") or {}
    if ftd.get("fan_id"):
        return ftd["fan_id"]
    return ((blob.get("identities") or {}).get("fan") or {}).get("id")

@with_retry(tries=2)
def fetch_blob(url: str, cookies: dict):
    import httpx
    r = httpx.get(url, headers={"User-Agent": UA}, cookies=cookies or {},
                  timeout=20, follow_redirects=True)
    r.raise_for_status()
    return extract_data_blob(r.text)

def get_fresh_crumb(cookies: dict, url: str = "https://bandcamp.com/"):
    """Récupère un crumb frais (il tourne et est lié à la page). Cf. spec §15."""
    html = fetch_page(url) if not cookies else None
    if cookies:
        import httpx
        r = httpx.get(url, headers={"User-Agent": UA}, cookies=cookies,
                      timeout=20, follow_redirects=True)
        r.raise_for_status()
        html = r.text
    crumbs = extract_crumbs(html or "")
    return (crumbs.get("collect_item_cb") or crumbs.get("/collect_item_cb")
            or fetch_blob(url, cookies).get("crumb"))

# --- wishlist / "like" (§15) ------------------------------------------------
WISHLIST_PATH = "/collect_item_cb"

def load_auth():
    from .secrets_store import load_json
    return load_json("bandcamp_auth.enc")  # {cookies:{}, fan_id:int}

def _wishlist_request_context(release_url: str | None):
    base_url = (release_url or HOME_URL).strip() or HOME_URL
    parsed = urlparse(base_url)
    scheme = parsed.scheme or "https"
    netloc = parsed.netloc or "bandcamp.com"
    host = (parsed.hostname or "bandcamp.com").lower()
    is_bandcamp_host = host == "bandcamp.com" or host.endswith(".bandcamp.com")
    if is_bandcamp_host:
        origin = f"{scheme}://{netloc}"
        return {
            "url": origin + WISHLIST_PATH,
            "origin": origin,
            "referer": base_url,
            "custom_domain_host": None,
        }
    return {
        "url": "https://bandcamp.com" + WISHLIST_PATH,
        "origin": f"{scheme}://{netloc}",
        "referer": base_url,
        "custom_domain_host": host,
    }

def _release_like_metadata(release_url: str | None, cookies: dict | None = None):
    if not release_url:
        return {}
    if cookies:
        import httpx
        r = httpx.get(release_url, headers={"User-Agent": UA}, cookies=cookies,
                      timeout=20, follow_redirects=True)
        r.raise_for_status()
        html = r.text
    else:
        html = fetch_page(release_url)
    info = parse_tralbum(html) or {}
    blob = extract_data_blob(html)
    fan_tralbum_data = blob.get("fan_tralbum_data") or {}
    crumbs = extract_crumbs(html)
    return {
        "band_id": info.get("band_id") or fan_tralbum_data.get("band_id"),
        "fan_id": fan_tralbum_data.get("fan_id") or fan_id_from_blob(blob),
        "ref_token": extract_referrer_token(html),
        "crumb": crumbs.get("collect_item_cb") or crumbs.get("/collect_item_cb"),
    }

def _json_or_none(response):
    ctype = response.headers.get("content-type", "")
    if ctype.startswith("application/json"):
        return response.json()
    return None

def wishlist_add(item_id: int, item_type: str, auth: dict | None = None,
                 release_url: str | None = None, track_id: int | None = None):
    import httpx
    auth = auth or load_auth()
    if not auth:
        raise RuntimeError("Auth Bandcamp absente — lancer l'outil de setup (spec §15)")
    cookies = auth.get("cookies", {})
    meta = _release_like_metadata(release_url, cookies)
    req = _wishlist_request_context(release_url)
    crumb = meta.get("crumb") or auth.get("crumb") or get_fresh_crumb(cookies, release_url or HOME_URL)
    fan_id = meta.get("fan_id") or auth.get("fan_id")
    target_item_id = track_id or item_id
    target_item_type = "track" if track_id else normalize_item_type(item_type)
    payload = {
        "fan_id": fan_id,
        "item_id": target_item_id,
        "item_type": target_item_type,
    }
    if crumb:
        payload["crumb"] = crumb
    if meta.get("band_id"):
        payload["band_id"] = meta["band_id"]
    if meta.get("ref_token"):
        payload["ref_token"] = meta["ref_token"]
    if req["custom_domain_host"]:
        payload["custom_domain_host"] = req["custom_domain_host"]

    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": req["origin"],
        "Referer": req["referer"],
    }
    for _ in range(2):
        r = httpx.post(req["url"], data=payload, cookies=cookies, headers=headers,
                       timeout=20, follow_redirects=True)
        data = _json_or_none(r)
        if data and str(data.get("error", "")).lower() == "invalid_crumb" and data.get("crumb"):
            payload["crumb"] = data["crumb"]
            continue
        if r.is_error:
            logger.warning("Bandcamp wishlist HTTP error", extra={
                "status_code": r.status_code, "url": req["url"], "item_id": target_item_id
            })
            r.raise_for_status()
        if data and data.get("error"):
            logger.warning("Bandcamp wishlist refused request: %s", data)
            raise RuntimeError(data.get("error_message") or data.get("exception") or str(data["error"]))
        return data if data is not None else {"ok": True}
    raise RuntimeError("Bandcamp a refusé le crumb retourné par le serveur")
