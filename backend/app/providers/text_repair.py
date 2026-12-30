"""Repair HTML entities that lost their "&" upstream.

Some PubMed and Crossref records contain "0.76 plusmn; 1.4" where the source meant "0.76 ± 1.4":
the "&" of "&plusmn;" was dropped before the record reached us. We only repair a short list of
symbol names common in abstracts, so ordinary words before a semicolon are never touched.
"""

import re

_SYMBOLS = {
    "plusmn": "±", "times": "×", "deg": "°", "micro": "µ", "middot": "·", "minus": "−",
    "ndash": "–", "mdash": "—", "asymp": "≈", "ne": "≠", "le": "≤", "ge": "≥",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "kappa": "κ", "chi": "χ",
    "sup2": "²", "sup3": "³",
}

# The name must stand alone: not part of a longer word and not already preceded by "&".
_BARE = re.compile(r"(?<![&\w])(" + "|".join(_SYMBOLS) + r");")


def repair_bare_entities(text: str) -> str:
    return _BARE.sub(lambda m: _SYMBOLS[m.group(1)], text)
