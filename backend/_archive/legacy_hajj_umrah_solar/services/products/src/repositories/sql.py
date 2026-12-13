"""Small SQL building blocks shared by the catalogue repositories.

psycopg binds values but never identifiers, so the ``INSERT``/``ON CONFLICT``
statements build their column lists from Python mappings. Only names that
already live in this package (the category handler's column map, the
whitelisted detail table names) ever reach an f-string, and every identifier is
checked against a strict pattern first.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")


def ordered_params(
    values: Mapping[str, Any],
    allowed: Iterable[str] | None = None,
) -> tuple[list[str], list[Any]]:
    """Return ``(columns, params)`` for a dynamic ``INSERT``/``UPDATE``, A→Z.

    Sorting keeps the generated SQL stable, so the same edit always produces
    the same statement and the query logs stay readable. ``allowed`` is the
    per-statement column whitelist; ``tenant_id`` and ``category`` are absent
    from the update whitelist on purpose, so a request can never move a row to
    another tenant or tab.
    """
    allowed_set = set(allowed) if allowed is not None else None
    columns: list[str] = []
    params: list[Any] = []

    for column in sorted(values):
        if not _IDENTIFIER.match(column):
            raise ValueError(f"Unsafe SQL identifier: {column!r}")
        if allowed_set is not None and column not in allowed_set:
            raise ValueError(f"Column {column!r} cannot be written here")
        columns.append(column)
        params.append(values[column])

    return columns, params


def placeholders(count: int) -> str:
    """Return ``%s, %s, ...`` for ``count`` bound parameters."""
    return ", ".join(["%s"] * count)


def like_pattern(term: str) -> str:
    """Escape LIKE wildcards so a search for ``50%`` matches the literal text."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
