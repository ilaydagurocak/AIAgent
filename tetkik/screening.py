"""Name screening against a watchlist (sanctions / PEP).

Runs locally and deterministically. The language model never sees the raw
names; it only sees entry IDs, scores and whether country and birth year match.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .models import WatchlistEntry

_FOLD = str.maketrans({
    "İ": "I", "ı": "I", "i": "I", "Ş": "S", "ş": "S", "Ğ": "G", "ğ": "G",
    "Ü": "U", "ü": "U", "Ö": "O", "ö": "O", "Ç": "C", "ç": "C",
    "Â": "A", "â": "A", "Î": "I", "î": "I", "Û": "U", "û": "U",
})
_COMPANY_WORDS = {"AS", "A", "S", "LTD", "STI", "SAN", "TIC", "VE", "LLC", "INC", "GMBH", "CO"}


def normalize(name: str) -> str:
    s = name.translate(_FOLD).upper()
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    toks = [t for t in s.split() if t not in _COMPANY_WORDS]
    return " ".join(toks)


def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    direct = SequenceMatcher(None, na, nb).ratio()
    sorted_a, sorted_b = " ".join(sorted(na.split())), " ".join(sorted(nb.split()))
    swapped = SequenceMatcher(None, sorted_a, sorted_b).ratio()
    return round(max(direct, swapped), 3)


def screen(
    name: str,
    watchlist: list[WatchlistEntry],
    threshold: float,
    country: str | None = None,
    birth_year: int | None = None,
) -> list[dict]:
    hits = []
    for e in watchlist:
        score = similarity(name, e.name)
        if score >= threshold:
            hits.append({
                "entry_id": e.entry_id,
                "list_type": e.list_type,
                "score": score,
                "country_match": None if country is None else country == e.country,
                "birth_year_match": None
                if birth_year is None or e.birth_year is None
                else birth_year == e.birth_year,
                "entry_country": e.country,
            })
    hits.sort(key=lambda h: -h["score"])
    return hits
