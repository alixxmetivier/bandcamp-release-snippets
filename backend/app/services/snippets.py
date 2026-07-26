"""Découpage d'un mp3 en N snippets (ffmpeg -c copy, sans ré-encodage). Cf. spec §3.3."""
import os
import subprocess
from ..config import snippet_start_positions

def compute_slices(duration_sec: float, n: int, length_sec: int,
                   start_pct=15, end_pct=85):
    """Retourne les temps de DEBUT (secondes) de chaque snippet, avec garde-fous."""
    slices = []
    for p in snippet_start_positions(n, start_pct, end_pct):
        start = duration_sec * p / 100.0
        # garde-fou : ne pas déborder de la piste -> décaler à gauche si besoin
        start = max(0.0, min(start, max(0.0, duration_sec - length_sec)))
        slices.append(round(start, 3))
    return slices

def make_snippets(src_path: str, out_dir: str, duration_sec: float,
                  n: int, length_sec: int, start_pct=15, end_pct=85):
    os.makedirs(out_dir, exist_ok=True)
    results = []
    for i, start in enumerate(compute_slices(duration_sec, n, length_sec,
                                             start_pct, end_pct), start=1):
        dst = os.path.join(out_dir, f"snip_{i}.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-ss", str(start), "-i", src_path,
             "-t", str(length_sec), "-c", "copy", dst],
            check=True, capture_output=True,
        )
        results.append(dict(index=i, start_sec=start,
                            length_sec=length_sec, file_path=dst))
    return results

def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        check=True, capture_output=True, text=True,
    )
    return float(out.stdout.strip())
