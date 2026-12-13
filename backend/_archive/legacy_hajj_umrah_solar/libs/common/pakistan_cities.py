"""
Reference list of major Pakistan cities for contact-intake parsing.

Used to extract/normalize city names from Roman Urdu + English replies and to
avoid confusing city tokens with names or country names inside longer sentences.
"""

from __future__ import annotations

import re
from typing import Dict, FrozenSet, Optional, Sequence

# Major cities / urban centres commonly used for branch routing (Pakistan market).
PAKISTAN_MAJOR_CITIES: tuple[str, ...] = (
    "Abbottabad",
    "Attock",
    "Bahawalnagar",
    "Bahawalpur",
    "Bannu",
    "Burewala",
    "Chakwal",
    "Charsadda",
    "Chiniot",
    "Dera Ghazi Khan",
    "Dera Ismail Khan",
    "Faisalabad",
    "Gilgit",
    "Gujranwala",
    "Gujrat",
    "Gwadar",
    "Hafizabad",
    "Haripur",
    "Hyderabad",
    "Islamabad",
    "Jacobabad",
    "Jhang",
    "Jhelum",
    "Kasur",
    "Khanewal",
    "Kharian",
    "Kohat",
    "Lahore",
    "Larkana",
    "Layyah",
    "Mandi Bahauddin",
    "Mansehra",
    "Mardan",
    "Mianwali",
    "Mirpur",
    "Mirpur Khas",
    "Multan",
    "Muzaffarabad",
    "Muzaffargarh",
    "Nawabshah",
    "Nowshera",
    "Okara",
    "Pakpattan",
    "Peshawar",
    "Quetta",
    "Rawalpindi",
    "Rahim Yar Khan",
    "Sahiwal",
    "Sargodha",
    "Sheikhupura",
    "Shikarpur",
    "Sialkot",
    "Skardu",
    "Sukkur",
    "Swat",
    "Taxila",
    "Toba Tek Singh",
    "Vehari",
    "Wah Cantonment",
    "Wazirabad",
)

# Common Roman Urdu / typo surface forms → canonical city name.
_CITY_ALIASES: Dict[str, str] = {
    "lahor": "Lahore",
    "laore": "Lahore",
    "lahoe": "Lahore",
    "laahore": "Lahore",
    "karachi": "Karachi",
    "khi": "Karachi",
    "isl": "Islamabad",
    "isb": "Islamabad",
    "islamabad": "Islamabad",
    "rawalpindi": "Rawalpindi",
    "pindi": "Rawalpindi",
    "rwp": "Rawalpindi",
    "faisalabad": "Faisalabad",
    "lyallpur": "Faisalabad",
    "multan": "Multan",
    "peshawar": "Peshawar",
    "peshawer": "Peshawar",
    "quetta": "Quetta",
    "sialkot": "Sialkot",
    "gujranwala": "Gujranwala",
    "gujrat": "Gujrat",
    "hyderabad": "Hyderabad",
    "sargodha": "Sargodha",
    "bahawalpur": "Bahawalpur",
    "sukkur": "Sukkur",
    "larkana": "Larkana",
    "sheikhupura": "Sheikhupura",
    "kasur": "Kasur",
    "mardan": "Mardan",
    "sahiwal": "Sahiwal",
    "jhelum": "Jhelum",
    "okara": "Okara",
    "wah": "Wah Cantonment",
    "wah cantt": "Wah Cantonment",
    "mirpur": "Mirpur",
    "muzaffarabad": "Muzaffarabad",
    "gilgit": "Gilgit",
    "mansehra": "Mansehra",
    "abbottabad": "Abbottabad",
    "abbotabad": "Abbottabad",
}

_CANONICAL_BY_LOWER: Dict[str, str] = {
    city.lower(): city for city in PAKISTAN_MAJOR_CITIES
}
_CANONICAL_BY_LOWER.update({k.lower(): v for k, v in _CITY_ALIASES.items()})

_ACK_TOKENS: FrozenSet[str] = frozenset(
    {
        "ok",
        "okay",
        "k",
        "yes",
        "yeah",
        "yep",
        "yup",
        "no",
        "nope",
        "ji",
        "jee",
        "theek",
        "thik",
        "bilkul",
        "sure",
        "thanks",
        "thank",
        "shukriya",
        "correct",
        "right",
        "done",
        "alright",
        "samajh",
        "gaya",
        "gayi",
    }
)

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-']*")


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def normalize_pakistan_city(value: str) -> Optional[str]:
    """Return canonical city name when ``value`` matches a known Pakistan city."""
    text = re.sub(r"\s+", " ", (value or "").strip(" ,;-.!?"))
    if not text:
        return None
    lowered = text.lower()
    if lowered in _CANONICAL_BY_LOWER:
        return _CANONICAL_BY_LOWER[lowered]

    # Fuzzy match short typos (e.g. lahoe → Lahore) for tokens ≥ 4 chars.
    if len(lowered) >= 4:
        best: Optional[str] = None
        best_dist = 3
        for key, canonical in _CANONICAL_BY_LOWER.items():
            if abs(len(key) - len(lowered)) > 2:
                continue
            dist = _levenshtein(lowered, key)
            if dist < best_dist:
                best_dist = dist
                best = canonical
        if best is not None:
            return best
    return None


def is_known_pakistan_city(value: str) -> bool:
    """True when ``value`` resolves to a major Pakistan city."""
    return normalize_pakistan_city(value) is not None


def extract_pakistan_city_from_text(text: str) -> Optional[str]:
    """
    Scan ``text`` for a known Pakistan city, ignoring acknowledgment filler tokens.

    Handles replies like ``Okay lahore``, ``Theek hai, Karachi se hun``, etc.
    """
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return None

    # Whole-string match first (after stripping ack prefix).
    stripped = _strip_ack_prefix(raw)
    whole = normalize_pakistan_city(stripped)
    if whole:
        return whole

    for token in _TOKEN_RE.findall(raw):
        if token.lower() in _ACK_TOKENS:
            continue
        matched = normalize_pakistan_city(token)
        if matched:
            return matched

    # Multi-word city names (e.g. Dera Ghazi Khan, Wah Cantonment).
    lowered = raw.lower()
    for alias, canonical in sorted(_CITY_ALIASES.items(), key=lambda x: -len(x[0])):
        if alias in lowered:
            return canonical
    for city in sorted(PAKISTAN_MAJOR_CITIES, key=len, reverse=True):
        if city.lower() in lowered:
            return city
    return None


def pakistan_cities_reference_for_prompt(*, max_cities: int = 40) -> str:
    """Compact comma-separated list for LLM / system prompt context."""
    cities = PAKISTAN_MAJOR_CITIES[:max_cities]
    return ", ".join(cities)


def _strip_ack_prefix(text: str) -> str:
    cleaned = text.strip(" ,;-.!?")
    tokens = cleaned.split()
    while tokens and tokens[0].lower().rstrip(".!?,") in _ACK_TOKENS:
        tokens.pop(0)
    while tokens and tokens[-1].lower().rstrip(".!?,") in _ACK_TOKENS:
        tokens.pop()
    return " ".join(tokens)
