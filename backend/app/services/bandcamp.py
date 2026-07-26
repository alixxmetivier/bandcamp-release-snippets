"""Résolution page release + téléchargement + wishlist. Cf. spec §3.2/§14/§15."""
from __future__ import annotations   # annotations lazy -> compatible Python 3.9
import json
import os
from bs4 import BeautifulSoup
from .http_util import with_retry

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")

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
        tracks.append(dict(
            track_id=t.get("track_id") or t.get("id"),
            title=t.get("title"),
            stream_url=mp3,
            duration_sec=t.get("duration"),
            purchase_only=mp3 is None,
        ))
    return dict(
        artist=data.get("artist"),
        title=current.get("title"),
        item_id=data.get("id"),
        item_type=data.get("item_type"),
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

def fan_id_from_blob(blob: dict):
    fd = blob.get("fan_data") or {}
    if fd.get("fan_id"):
        return fd["fan_id"]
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
    return fetch_blob(url, cookies).get("crumb")

# --- wishlist / "like" (§15) ------------------------------------------------
# NB : cookies + fan_id viennent du coffre (outil de setup Playwright) ; le crumb
# est récupéré à la volée. TODO §15 : confirmer l'URL/les clés exactes du payload
# par UNE capture DevTools d'un vrai clic coeur — module isolé, correction en 1 ligne.
WISHLIST_URL = "https://bandcamp.com/api/fancollection/1/collect_item_cb"

def load_auth():
    from .secrets_store import load_json
    return load_json("bandcamp_auth.enc")  # {cookies:{}, fan_id:int}

def wishlist_add(item_id: int, item_type: str, auth: dict | None = None):
    import httpx
    auth = auth or load_auth()
    if not auth:
        raise RuntimeError("Auth Bandcamp absente — lancer l'outil de setup (spec §15)")
    cookies = auth.get("cookies", {})
    crumb = auth.get("crumb") or get_fresh_crumb(cookies)
    payload = {"fan_id": auth["fan_id"], "item_id": item_id, "item_type": item_type}
    if crumb:
        payload["crumb"] = crumb
    r = httpx.post(WISHLIST_URL, json=payload, cookies=cookies,
                   headers={"User-Agent": UA, "X-Requested-With": "XMLHttpRequest",
                            "Referer": "https://bandcamp.com/"}, timeout=20)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    return r.json() if ctype.startswith("application/json") else {"ok": True}
