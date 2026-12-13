"""Optional governed membership ID filters for Module 6 structured retrieval."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GovernedContentIdFilters:
    """
    Exact content IDs permitted by an ACTIVE runtime knowledge version.

    ``None`` field values mean ungoverned (no ID restriction for that type).
    Empty frozensets mean governed with zero permitted IDs for that type.
    """

    country_ids: frozenset[str] | None = None
    university_ids: frozenset[str] | None = None
    program_ids: frozenset[str] | None = None
    document_ids: frozenset[str] | None = None
    faq_ids: frozenset[str] | None = None
    instruction_ids: frozenset[str] | None = None


__all__ = ["GovernedContentIdFilters"]
