"""Shared vocabulary for internal contact notes.

The colour keys are checked by ``contact_notes.color`` in
``d9e0f1a2b3c4_add_contact_notes`` and mirrored by ``ContactNoteColor`` in
``frontend/src/features/contacts/types.ts``; adding one here means editing all
three places together.
"""

from __future__ import annotations

NOTE_COLORS: tuple[str, ...] = (
    "yellow",
    "green",
    "blue",
    "grey",
    "teal",
    "pink",
    "orange",
    "red",
    "purple",
    "cyan",
)

DEFAULT_NOTE_COLOR = "yellow"

# Matches the composer's counters and the varchar in the migration.
TITLE_MAX_LENGTH = 120
BODY_MAX_LENGTH = 65000

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
