"""Question-group hints and examples. These are not a numbered script."""

from __future__ import annotations

from backend.services.chatbot.src.domain.enums import UmrahSubType
from backend.services.chatbot.src.domains.umrah.questions.catalog import (
    example_for as catalog_example_for,
)
from backend.services.chatbot.src.domains.umrah.questions.custom import (
    example_for as custom_example_for,
)

PACKAGE_STYLE_PROMPT = "Which style of package do you want: catalog or custom?"


def example_for(sub_type: str | None, field_names: tuple[str, ...]) -> str | None:
    """Return the example sentence for the group that covers these fields."""
    if sub_type == UmrahSubType.CATALOG.value:
        return catalog_example_for(field_names)
    if sub_type == UmrahSubType.CUSTOM.value:
        return custom_example_for(field_names)
    return None
