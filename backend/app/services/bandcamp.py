"""Résolution page release + téléchargement + wishlist. Cf. spec §3.2/§14/§15."""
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

# --- wishlist / "like" (§15) ------------------------------------------------
# TODO §15 : confirmer l'URL et les clés exactes du payload en capturant un vrai
# clic coeur (DevTools -> Réseau). Le reste du plumbing (cookies, fan_id, crumb)
# est prêt ; ce module est isolé pour une correction en une ligne.
WISHLIST_URL = "https://bandcamp.com/api/fancollection/1/collect_item_cb"

def load_auth():
    from .secrets_store import load_json
    return load_json("bandcamp_auth.enc")  # {cookies:{}, fan_id:int, crumb:str}

def wishlist_add(item_id: int, item_type: str, auth: dict | None = None):
    import httpx
    auth = auth or load_auth()
    if not auth:
        raise RuntimeError("Auth Bandcamp absente — importer cookies+fan_id+crumb (spec §15)")
    payload = {"fan_id": auth["fan_id"], "item_id": item_id,
               "item_type": item_type, "crumb": auth.get("crumb")}
    r = httpx.post(WISHLIST_URL, json=payload, cookies=auth.get("cookies", {}),
                   headers={"User-Agent": UA, "X-Requested-With": "XMLHttpRequest",
                            "Referer": "https://bandcamp.com/"}, timeout=20)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    return r.json() if ctype.startswith("application/json") else {"ok": True}
