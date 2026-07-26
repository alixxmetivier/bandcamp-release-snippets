"""Profil par défaut et helpers de configuration."""
from dataclasses import dataclass

# Bornes / défauts (cf. spec §7)
SNIPPET_COUNT_MIN = 1
SNIPPET_COUNT_MAX = 8
SNIPPET_LENGTH_MIN = 15
SNIPPET_LENGTH_MAX = 45
DEFAULTS = dict(
    snippet_count=4,
    snippet_length_sec=15,
    emails_per_session=10,
    gmail_lookback_days=30,
    keep_full_track=True,
    pos_start_pct=15,
    pos_end_pct=85,
)

def clamp_length(v: int) -> int:
    return max(SNIPPET_LENGTH_MIN, min(SNIPPET_LENGTH_MAX, int(v)))

def clamp_count(v: int) -> int:
    return max(SNIPPET_COUNT_MIN, min(SNIPPET_COUNT_MAX, int(v)))

def snippet_start_positions(n: int, start_pct=15, end_pct=85):
    """Positions (en % de la durée) du DEBUT de chaque snippet, réparties uniformément.
    N=4 -> 15/38/62/85 ; N=3 -> 15/50/85."""
    if n <= 1:
        return [(start_pct + end_pct) / 2]
    step = (end_pct - start_pct) / (n - 1)
    return [round(start_pct + step * i, 2) for i in range(n)]
