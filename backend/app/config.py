"""Réglages par défaut et bornes (cf. spec §7)."""

SNIPPET_COUNT_MIN = 1
SNIPPET_COUNT_MAX = 8
SNIPPET_LENGTH_MIN = 5
SNIPPET_LENGTH_MAX = 45
DEFAULTS = dict(
    snippet_count=4,
    snippet_length_sec=15,
    gmail_lookback_days=30,
)

def clamp_length(v: int) -> int:
    return max(SNIPPET_LENGTH_MIN, min(SNIPPET_LENGTH_MAX, int(v)))

def clamp_count(v: int) -> int:
    return max(SNIPPET_COUNT_MIN, min(SNIPPET_COUNT_MAX, int(v)))
