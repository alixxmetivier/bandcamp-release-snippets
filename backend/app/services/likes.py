"""Prélikes regroupés par release. Règle : si toutes les pistes d'une release sont
prélikées, ou si l'une d'elles n'est pas vendue seule, on like l'album et non les pistes."""
import json

from sqlmodel import select

from .. import models

def release_track_ids(session, release) -> list:
    """Toutes les pistes connues de la release (vide si le lecteur ne l'a jamais chargée)."""
    if release.track_ids:
        return json.loads(release.track_ids)
    return list(session.exec(select(models.Track.id)
                             .where(models.Track.release_id == release.id)).all())

def grouped_prelikes(session) -> list:
    prelikes = session.exec(select(models.Prelike).order_by(models.Prelike.added_at)).all()
    added = {p.track_id: p.added_at for p in prelikes}
    if not added:
        return []
    tracks = {t.id: t for t in session.exec(
        select(models.Track).where(models.Track.id.in_(list(added)))).all()}

    # Albums complets d'abord, du plus grand au plus petit : une piste sortie en single puis
    # sur un album n'est comptée qu'une fois.
    full = []
    for rel in session.exec(select(models.Release)).all():
        ids = release_track_ids(session, rel)
        if ids and all(i in added for i in ids):
            full.append((rel, ids))
    full.sort(key=lambda x: len(x[1]), reverse=True)

    groups, used = [], set()
    for rel, ids in full:
        if used.isdisjoint(ids):
            used.update(ids)
            groups.append(_group(rel, ids, tracks, added, complete=True))
    rest = {}
    for tid in added:
        if tid not in used and tid in tracks:
            rest.setdefault(tracks[tid].release_id, []).append(tid)
    for rid, ids in rest.items():
        rel = session.get(models.Release, rid)
        if rel:
            groups.append(_group(rel, ids, tracks, added, complete=False))
    return sorted(groups, key=lambda g: g["added_at"], reverse=True)

def _group(rel, ids, tracks, added, complete):
    album_only = any(i in tracks and tracks[i].album_only for i in ids)
    return {
        "release": rel.model_dump(), "complete": complete,
        # Une release « /track/ » n'a pas de page d'album : toujours likée comme morceau.
        "like_album": "/track/" not in rel.url and (album_only or (complete and len(ids) > 1)),
        "added_at": max(added[i] for i in ids),
        "tracks": [{"id": i, "title": tracks[i].title if i in tracks else None,
                    # Sans adresse connue : page de l'album, où l'extension retrouve le morceau.
                    "url": (tracks[i].url if i in tracks else None) or rel.url} for i in ids],
    }
