"""Résolution d'une page release + action wishlist. Cf. spec §3.2 / §3.5."""
import json
from bs4 import BeautifulSoup

def parse_tralbum(html: str):
    """Extrait le JSON data-tralbum d'une page release Bandcamp."""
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
        item_type=data.get("item_type"),   # 'a' album | 't' track
        tracks=tracks,
    )

def wishlist_add(cookies: dict, fan_id: int, item_id: int, item_type: str, crumb: str):
    """Ajoute un item à la wishlist (le 'like' / coeur).

    TODO: l'endpoint interne exact (POST /api/fancollection/1/…) n'est pas documenté.
    A capturer UNE FOIS depuis l'onglet Réseau du navigateur lors d'un vrai clic coeur,
    puis implémenter ici l'appel authentifié (cookies + fan_id + crumb). Cf. spec §3.5.
    """
    raise NotImplementedError("Endpoint wishlist à capturer — voir docs/spec.md §3.5")
