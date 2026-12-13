"""Deriving immutable slugs from the labels staff type.

Both ``lead_stages`` and ``lead_sources`` are keyed on a slug that the rows
pointing at them store (``leads.stage``, ``leads.source``), so renaming a label
never rewrites stored leads. The slug has to fit ``VARCHAR(60)`` on both sides,
hence the cap.
"""

import re

# Anything that is not a letter or digit becomes the separator, so "Email sent"
# and "Email  /  sent" produce the same slug.
_SEPARATOR_RE = re.compile(r"[^a-z0-9]+")


def slugify_label(name: str, *, max_length: int = 60) -> str:
    """Return the slug a label is stored under, or ``""`` when it has no letters."""
    slug = _SEPARATOR_RE.sub("_", (name or "").strip().lower()).strip("_")
    return slug[:max_length].strip("_")
