"""Normalize city names for branch routing lookups."""

from __future__ import annotations

import re
from typing import List, Optional


def normalize_city_name(value: Optional[str]) -> Optional[str]:
    """Return a lowercase, whitespace-collapsed city key for lookup."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value).strip().lower())
    return text or None


def dedupe_city_names(cities: List[str]) -> List[str]:
    """
    Trim city display names and drop duplicates (case-insensitive).

    Preserves first-seen casing for each normalized key.
    """
    seen: set[str] = set()
    result: List[str] = []
    for raw in cities:
        display = str(raw).strip()
        if not display:
            continue
        key = normalize_city_name(display)
        if key is None or key in seen:
            continue
        seen.add(key)
        result.append(display)
    return result
