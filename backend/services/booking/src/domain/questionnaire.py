"""Server-side reading of the questionnaire: what is asked, shown and stored.

``booking_form.json`` is authored for the browser — ``website/assets/js/booking.js``
turns it into fields — so this module is the same document read from the other
side: it decides which answers a profession's form can contain, which of them are
currently visible, and what shape reaches the database. One file, two readers,
no second copy of the rules (BookCallStrategy.md §8.3).

Three properties are worth keeping in mind before editing:

* **Everything is optional.** The product decision is that the questions help
  the accountant prepare, they never block a booking, so an empty answer set is
  valid for every profession. ``show_if``/``hide_if`` change what is asked, not
  whether the visitor may continue.
* **Answers are normalised, never trusted.** Option values are checked against
  the question's own allowlist, hidden questions are dropped, and text is
  clipped. A single-select becomes a one-element list, so ``answers`` has one
  shape (``{question_id: [option, …]}`` plus ``{question_id}_other: "text"``)
  whatever the widget was.
* **A profession change prunes the previous section.** Only the universal
  questions and the chosen profession's block survive, which is exactly the
  content.md §2 rule: answers about the previous profession must not follow the
  visitor to the new one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from backend.libs.common.exceptions import ErrorCode, ValidationException
from backend.services.booking.src.domain import refs

# Widgets that pick from a fixed list vs. widgets that accept text.
OPTION_TYPES = frozenset({"single", "multi"})
TEXT_TYPES = frozenset({"text", "textarea", "number"})
KNOWN_TYPES = OPTION_TYPES | TEXT_TYPES

# ``booking_question_answers.answer_type`` vocabulary (ANSWER_TYPES in the
# model): a textarea is stored as text, because the row records what kind of
# answer it was, not which control rendered it.
STORAGE_TYPE = {
    "single": "single",
    "multi": "multi",
    "text": "text",
    "textarea": "text",
    "number": "number",
}

# Suffix of the free-text field an ``other`` option reveals. The shipped client
# writes ``<qid>_other``; the strategy document spells it ``<qid>__other``, so
# both are read and one form is stored.
OTHER_SUFFIX = "_other"
OTHER_SUFFIX_LEGACY = "__other"

# Caps that keep one row (and one request) bounded. The questions never need
# more: the longest current answer is a sentence.
MAX_TEXT = 2000
MAX_OTHER = 200
MAX_NUMBER = 100_000

UNIVERSAL = "universal"

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Option:
    """One selectable value of a question."""

    value: str
    label: str
    exclusive: bool = False
    other: bool = False
    hide_if: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class Question:
    """One question, flattened from the JSON so callers never re-parse it."""

    id: str
    label: str
    type: str
    section: str
    options: Tuple[Option, ...] = ()
    show_if: Any = None
    help: Optional[str] = None
    max_items: Optional[int] = None

    @property
    def is_multi(self) -> bool:
        return self.type == "multi"

    @property
    def storage_type(self) -> str:
        return STORAGE_TYPE[self.type]

    def option(self, value: str) -> Optional[Option]:
        for candidate in self.options:
            if candidate.value == value:
                return candidate
        return None


@dataclass(frozen=True)
class Bank:
    """Every question one profession can be asked, in render order."""

    profession: str
    section: Optional[str]
    questions: Tuple[Question, ...]
    replaced: Tuple[str, ...]
    by_id: Mapping[str, Question]


def _clip(value: str, limit: int) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", str(value or "")).strip()
    return cleaned[:limit]


def _validate_rule(rule: Any, where: str) -> None:
    """Fail loudly on a malformed condition: this is a config bug, not input."""
    rules = rule if isinstance(rule, (list, tuple)) else [rule]
    for item in rules:
        if not isinstance(item, Mapping) or not item.get("question"):
            raise RuntimeError(f"{where}: show_if must name a question ({item!r})")
        operators = {"in", "not_in", "equals"} & set(item)
        if len(operators) != 1:
            raise RuntimeError(f"{where}: show_if needs exactly one of in/not_in/equals")


def _build_question(raw: Mapping[str, Any], section: str) -> Question:
    question_id = str(raw.get("id") or "").strip()
    if not question_id:
        raise RuntimeError(f"{section}: a question is missing its id")

    kind = str(raw.get("type") or "").strip().lower()
    if kind not in KNOWN_TYPES:
        raise RuntimeError(f"{section}/{question_id}: unknown question type {kind!r}")

    options: List[Option] = []
    seen: set = set()
    for item in raw.get("options") or []:
        value = str(item.get("value") or "").strip()
        if not value:
            raise RuntimeError(f"{section}/{question_id}: an option has no value")
        if value in seen:
            raise RuntimeError(f"{section}/{question_id}: duplicate option {value!r}")
        seen.add(value)
        if item.get("hide_if") is not None:
            _validate_rule(item["hide_if"], f"{section}/{question_id}/{value}")
        options.append(
            Option(
                value=value,
                label=str(item.get("label") or value),
                exclusive=bool(item.get("exclusive")),
                other=bool(item.get("other")),
                hide_if=item.get("hide_if"),
            )
        )

    if kind in OPTION_TYPES and not options:
        raise RuntimeError(f"{section}/{question_id}: an option question needs options")

    if raw.get("show_if") is not None:
        _validate_rule(raw["show_if"], f"{section}/{question_id}")

    max_items = raw.get("max_items")
    return Question(
        id=question_id,
        label=str(raw.get("label") or question_id),
        type=kind,
        section=section,
        options=tuple(options),
        show_if=raw.get("show_if"),
        help=raw.get("help"),
        max_items=int(max_items) if isinstance(max_items, int) else None,
    )


@lru_cache(maxsize=None)
def bank_for(profession_id: str) -> Bank:
    """The question bank for one profession (universal + its own section)."""
    profile = refs.profession(profession_id)
    document = refs.booking_form()

    universal = [_build_question(raw, UNIVERSAL) for raw in document.get("universal") or []]
    section_questions: List[Question] = []
    section_block = (document.get("sections") or {}).get(profile.section or "", {}) or {}
    replaced = tuple(str(item) for item in (section_block.get("replaces") or []))
    for raw in section_block.get("questions") or []:
        # A section question replaces the universal question of the same name,
        # so the visitor is asked once and the section's wording wins.
        if any(existing.id == str(raw.get("id")) for existing in universal):
            raise RuntimeError(
                f"{profile.section}: question {raw.get('id')!r} collides with a universal question"
            )
        section_questions.append(_build_question(raw, profile.section or UNIVERSAL))

    questions = tuple(universal) + tuple(section_questions)
    by_id = {question.id: question for question in questions}
    if len(by_id) != len(questions):
        raise RuntimeError(f"{profession_id}: duplicate question id in one form")
    return Bank(
        profession=profile.id,
        section=profile.section,
        questions=questions,
        replaced=replaced,
        by_id=by_id,
    )


# --------------------------------------------------------------- visibility --


def values_of(answers: Mapping[str, Any], question_id: str) -> List[str]:
    """The selected values of a question, whatever shape they were stored in."""
    value = (answers or {}).get(question_id)
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def rule_matches(rule: Any, answers: Mapping[str, Any]) -> bool:
    """Evaluate one condition (or a list of them, all of which must hold)."""
    if not rule:
        return True
    if isinstance(rule, (list, tuple)):
        return all(rule_matches(item, answers) for item in rule)
    selected = values_of(answers, str(rule.get("question")))
    if "in" in rule:
        return any(value in {str(item) for item in rule["in"]} for value in selected)
    if "not_in" in rule:
        return not any(value in {str(item) for item in rule["not_in"]} for value in selected)
    return str(rule.get("equals")) in selected


def is_visible(question: Question, answers: Mapping[str, Any]) -> bool:
    """True when the visitor's current answers mean this question is asked."""
    return rule_matches(question.show_if, answers)


def option_visible(option: Option, answers: Mapping[str, Any]) -> bool:
    """True when a choice is still offered under the current answers.

    ``hide_if`` names the answers that *withdraw* the option, so an absent rule
    keeps it — the inverse of ``show_if``.
    """
    return not option.hide_if or not rule_matches(option.hide_if, answers)


# ------------------------------------------------------------- normalisation --


def _coerce_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def _storage_key(answers: Mapping[str, Any], question_id: str) -> Optional[str]:
    """The ``other`` free text for a question, in either spelling."""
    for suffix in (OTHER_SUFFIX, OTHER_SUFFIX_LEGACY):
        text = answers.get(f"{question_id}{suffix}")
        if isinstance(text, str) and text.strip():
            return text
    return None


def normalise(
    profession_id: str,
    answers: Mapping[str, Any],
    *,
    strict: bool = True,
) -> Dict[str, Any]:
    """Return the answers this profession's form can actually contain.

    Unknown question ids, questions from a section that is no longer relevant,
    questions hidden by the visitor's own answers and the free text of an
    unselected ``other`` option are all dropped: the stored payload is always the
    form the visitor was looking at.

    ``strict`` raises :class:`ValidationException` on an invalid value (used at
    confirm, where a mismatch means a stale or tampered body); the lenient mode
    drops what it cannot accept, which is what an autosaved draft wants.
    """
    bank = bank_for(profession_id)
    raw = dict(answers or {})
    clean: Dict[str, Any] = {}
    errors: List[Dict[str, str]] = []

    def reject(question: Question, message: str) -> None:
        errors.append({"field": question.id, "message": message})

    for question in bank.questions:
        # A section may retire a universal question (E5 replaces U4): the
        # universal wording must never be stored alongside it.
        if question.section == UNIVERSAL and question.id in bank.replaced:
            continue
        if not is_visible(question, clean):
            continue

        if question.type in OPTION_TYPES:
            values: List[str] = []
            for value in _coerce_list(raw.get(question.id)):
                option = question.option(value)
                if option is None:
                    reject(question, f"'{value}' is not one of the answers we offer")
                    continue
                if not option_visible(option, clean):
                    continue
                if value not in values:
                    values.append(value)

            exclusive = [option.value for option in question.options if option.exclusive]
            picked_exclusive = [value for value in values if value in exclusive]
            if picked_exclusive and len(values) > 1:
                if strict:
                    reject(question, "That answer cannot be combined with the others")
                values = picked_exclusive[:1]

            if question.type == "single" and len(values) > 1:
                if strict:
                    reject(question, "Choose one answer")
                values = values[:1]

            if question.max_items and len(values) > question.max_items:
                if strict:
                    reject(question, f"Choose at most {question.max_items} answers")
                values = values[: question.max_items]

            if values:
                clean[question.id] = values
                other_text = _storage_key(raw, question.id)
                if other_text and any(
                    (question.option(value) and question.option(value).other) for value in values
                ):
                    clean[f"{question.id}{OTHER_SUFFIX}"] = _clip(other_text, MAX_OTHER)
            continue

        if question.type == "number":
            raw_value = raw.get(question.id)
            if raw_value is None or isinstance(raw_value, bool) or str(raw_value).strip() == "":
                continue
            try:
                number = int(str(raw_value).strip())
            except (TypeError, ValueError):
                reject(question, "Enter a number")
                continue
            if number < 0 or number > MAX_NUMBER:
                if strict:
                    reject(question, "Enter a number we can accept")
                continue
            clean[question.id] = number
            continue

        text = raw.get(question.id)
        if text is None:
            continue
        cleaned = _clip(str(text), MAX_TEXT)
        if cleaned:
            clean[question.id] = cleaned

    if strict and errors:
        raise ValidationException(
            errors[0]["message"],
            error_code=ErrorCode.INVALID_VALUE,
            field=errors[0]["field"],
            details={"errors": errors},
        )
    return clean


def validate(profession_id: str, answers: Mapping[str, Any]) -> Dict[str, Any]:
    """``normalise`` in its strict form, for the confirm step."""
    return normalise(profession_id, answers, strict=True)


def answer_text_of(answers: Mapping[str, Any], question_id: str) -> Optional[str]:
    """Free text stored for a question (an ``other`` note or a text answer)."""
    other = _storage_key(answers, question_id)
    if other:
        return _clip(other, MAX_OTHER)
    value = (answers or {}).get(question_id)
    if isinstance(value, str) and value.strip():
        return _clip(value, MAX_TEXT)
    return None


def answer_rows(
    profession_id: str,
    answers: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    """One row per answered question, ready for ``booking_question_answers``.

    ``question_label`` and ``answer_type`` are copied now so a later edit to the
    questionnaire cannot rewrite what this visitor was asked. Only answered
    questions get a row: an unanswered optional question is not evidence.
    """
    bank = bank_for(profession_id)
    rows: List[Dict[str, Any]] = []
    position = 0
    for question in bank.questions:
        if question.section == UNIVERSAL and question.id in bank.replaced:
            continue
        if question.type in OPTION_TYPES:
            values = values_of(answers, question.id)
            text = answer_text_of(answers, question.id) if values else None
            if not values:
                continue
        else:
            values = []
            raw_value = (answers or {}).get(question.id)
            if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
                continue
            text = answer_text_of(answers, question.id)
            if question.type == "number":
                text = str(raw_value)
        rows.append(
            {
                "question_id": question.id,
                "section": question.section,
                "question_label": question.label,
                "answer_type": question.storage_type,
                "answer_values": list(values),
                "answer_text": text,
                "position": position,
            }
        )
        position += 1
    return rows


def section_labels() -> Dict[str, str]:
    """Section key -> the heading the visitor answered under.

    Stored answers carry only the section key (``universal`` or a profession
    slug), so the staff view resolves the heading here rather than keeping a
    second copy of the questionnaire's wording. An unknown key falls back to
    itself, which is what a section that was renamed or removed should do.
    """
    labels: Dict[str, str] = {UNIVERSAL: "General questions"}
    for key, block in (refs.booking_form().get("sections") or {}).items():
        title = str((block or {}).get("title") or key).strip()
        labels[str(key)] = title or str(key)
    return labels


def questions_for(profession_id: str) -> Tuple[Question, ...]:
    """The question list, exposed for tests and the staff detail view."""
    bank = bank_for(profession_id)
    return tuple(
        question
        for question in bank.questions
        if not (question.section == UNIVERSAL and question.id in bank.replaced)
    )


def clear_cache() -> None:
    """Drop the per-profession banks; used by tests after editing a fixture."""
    bank_for.cache_clear()


def iter_question_ids(profession_id: str) -> Iterable[str]:
    """Every question id the form can contain, in render order."""
    return (question.id for question in questions_for(profession_id))


__all__ = [
    "Bank",
    "Option",
    "Question",
    "answer_rows",
    "answer_text_of",
    "bank_for",
    "clear_cache",
    "is_visible",
    "iter_question_ids",
    "normalise",
    "questions_for",
    "rule_matches",
    "validate",
    "values_of",
]
