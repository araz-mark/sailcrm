"""
Industry-agnostic lead scoring (Phase B.3).

Defaults align with ``docs/StrixSol_Cursor_Prompt.md`` / ``docs/execution_plan.md``:
``scope_or_quote_discussed`` replaces a narrow ``budget_mentioned`` signal for
quotation-led and fixed-price verticals. Per-tenant overrides live in
``tenant_settings.sales_script`` as ``score_weights`` and ``booking_threshold``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, FrozenSet, Mapping, Optional, Set, Tuple

DEFAULT_SCORE_WEIGHTS: Dict[str, int] = {
    "name_given": 10,
    "phone_given": 20,
    "email_given": 15,
    "timeline_stated": 15,
    "scope_or_quote_discussed": 15,
    "booking_intent": 25,
    "objection_raised": -5,
}

DEFAULT_BOOKING_THRESHOLD: int = 55

SIGNAL_KEYS: FrozenSet[str] = frozenset(DEFAULT_SCORE_WEIGHTS.keys())

_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
)
_PHONE_RE = re.compile(
    r"(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,4}\)?[\s.\-]?)?\d{3,4}[\s.\-]?\d{3,4}(?:[\s.\-]?\d{2,5})?",
)
_NAME_MY_OR_CALL = re.compile(
    r"(?i)(?:my name is|call me)\s+([a-z][a-z'\-]*(?:\s+[a-z][a-z'\-]*){0,4})\b",
)
_NAME_THIS_IS = re.compile(
    r"\b[Tt]his is\s+([A-Z][a-z'\-]*(?:\s+[a-z][a-z'\-]*){0,4})\b",
)
_NAME_IM = re.compile(
    r"\b(?:I am|I'm)\s+([A-Z][a-z'\-]+(?:\s+[A-Z][a-z'\-]+){0,3})\b",
)
_TIMELINE_RE = re.compile(
    r"(?i)\b("
    r"asap|urgent|urgently|next week|next month|this quarter|q[1-4]\s*20\d{2}|"
    r"in \d+\s*(?:day|days|week|weeks|month|months)|"
    r"before (?:the end of|eoy)|by (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"deadline|timeline|time frame|timeframe|need (?:it|this) by"
    r")\b",
)
_SCOPE_QUOTE_RE = re.compile(
    r"(?i)\b("
    r"quote|quotation|estimate|pricing|price|how much|cost|costs|budget|investment|"
    r"proposal|pro forma|ballpark|per month|monthly fee|"
    r"looking for|interested in|need (?:a|an|the|help)|"
    r"visa|pr card|permanent resident|citizenship|"
    r"property|listing|bedroom|bathroom|sq\s*ft|square feet|"
    r"shopify|woocommerce|store|sku|inventory|"
    r"website|web app|software|crm|automation|integration|api"
    r")\b",
)
_BOOKING_RE = re.compile(
    r"(?i)\b("
    r"book(?:ing)?|schedule|set up a call|setup a call|arrange a call|"
    r"calendar|meeting|demo|consultation|appointment|"
    r"talk (?:to|with) someone|speak (?:to|with) someone|"
    r"call me|ring me|callback"
    r")\b",
)
_OBJECTION_RE = re.compile(
    r"(?i)\b("
    r"too expensive|can't afford|not sure|not ready|maybe later|thinking about it|"
    r"worried|concern|hesitant|pushy|don't trust|skeptical"
    r")\b",
)


def resolve_score_weights(sales_script: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    """Merge optional ``sales_script['score_weights']`` onto platform defaults."""
    weights = dict(DEFAULT_SCORE_WEIGHTS)
    if not sales_script:
        return weights
    raw = sales_script.get("score_weights")
    if not isinstance(raw, dict):
        return weights
    for key in SIGNAL_KEYS:
        if key not in raw:
            continue
        val = raw[key]
        try:
            iv = int(val)
        except (TypeError, ValueError):
            continue
        weights[key] = iv
    return weights


def resolve_booking_threshold(sales_script: Optional[Mapping[str, Any]]) -> int:
    """Read ``booking_threshold`` from sales_script or default."""
    if not sales_script:
        return DEFAULT_BOOKING_THRESHOLD
    raw = sales_script.get("booking_threshold")
    if raw is None:
        return DEFAULT_BOOKING_THRESHOLD
    try:
        return int(raw)
    except (TypeError, ValueError):
        return DEFAULT_BOOKING_THRESHOLD


def detect_signals_from_user_text(message: str) -> Dict[str, bool]:
    """
    Rule-based MVP signals from a single user utterance (no LLM).

    Intended to be merged with structured signals from entity / action extraction in Phase C.
    """
    text = (message or "").strip()
    base = {k: False for k in SIGNAL_KEYS}
    if not text:
        return base

    if _NAME_MY_OR_CALL.search(text) or _NAME_THIS_IS.search(text) or _NAME_IM.search(text):
        base["name_given"] = True
    if _EMAIL_RE.search(text):
        base["email_given"] = True
    if _PHONE_RE.search(text) and sum(c.isdigit() for c in text) >= 7:
        base["phone_given"] = True
    if _TIMELINE_RE.search(text):
        base["timeline_stated"] = True
    if _SCOPE_QUOTE_RE.search(text):
        base["scope_or_quote_discussed"] = True
    if _BOOKING_RE.search(text):
        base["booking_intent"] = True
    if _OBJECTION_RE.search(text):
        base["objection_raised"] = True

    return base


def merge_signal_maps(
    text_signals: Mapping[str, bool],
    structured_signals: Optional[Mapping[str, bool]],
) -> Dict[str, bool]:
    """Combine regex detection with optional structured flags (OR per key)."""
    out = {k: bool(text_signals.get(k)) for k in SIGNAL_KEYS}
    if not structured_signals:
        return out
    for key, val in structured_signals.items():
        if key in SIGNAL_KEYS and val:
            out[key] = True
    return out


def compute_score_increment(
    signals: Mapping[str, bool],
    weights: Mapping[str, int],
    already_applied: Set[str],
) -> Tuple[int, Set[str]]:
    """
    Sum weights only for signal keys not yet applied (one-time credit per conversation).

    Returns:
        (delta_points, newly_applied_keys)
    """
    delta = 0
    newly: Set[str] = set()
    for key in SIGNAL_KEYS:
        if not signals.get(key):
            continue
        if key in already_applied:
            continue
        w = int(weights.get(key, 0))
        delta += w
        newly.add(key)
    return delta, newly


def clamp_lead_score(value: Decimal) -> Decimal:
    """Clamp to [0, 100] for conversations.lead_score."""
    if value < 0:
        return Decimal("0")
    if value > 100:
        return Decimal("100")
    return value


@dataclass(frozen=True)
class LeadScoreApplyComputation:
    """Result of applying increments to a lead score (no DB)."""

    previous_score: Decimal
    new_score: Decimal
    delta: int
    newly_applied_signals: Tuple[str, ...]
    booking_threshold: int
    crossed_booking_threshold: bool


def apply_lead_score_rules(
    current_lead_score: Decimal,
    user_message: str,
    sales_script: Optional[Mapping[str, Any]] = None,
    applied_signals: Optional[Set[str]] = None,
    structured_signals: Optional[Mapping[str, bool]] = None,
) -> LeadScoreApplyComputation:
    """
    Full pure scoring step: detect signals, apply one-time weights, clamp.

    ``applied_signals`` is the set of signal keys already credited on this conversation
    (typically read from ``conversations.metadata['lead_scoring']['applied_signals']``).
    """
    weights = resolve_score_weights(sales_script)
    threshold = resolve_booking_threshold(sales_script)
    applied: Set[str] = set(applied_signals or ())

    text_s = detect_signals_from_user_text(user_message)
    merged = merge_signal_maps(text_s, structured_signals)
    delta, newly = compute_score_increment(merged, weights, applied)

    prev = current_lead_score
    new_raw = prev + Decimal(delta)
    new_score = clamp_lead_score(new_raw)

    crossed = prev < Decimal(threshold) <= new_score

    return LeadScoreApplyComputation(
        previous_score=prev,
        new_score=new_score,
        delta=delta,
        newly_applied_signals=tuple(sorted(newly)),
        booking_threshold=threshold,
        crossed_booking_threshold=crossed,
    )


def build_updated_metadata(
    existing_metadata: Optional[Mapping[str, Any]],
    applied_signals: Set[str],
) -> Dict[str, Any]:
    """Merge applied signal list into ``metadata['lead_scoring']``."""
    meta: Dict[str, Any] = dict(existing_metadata) if existing_metadata else {}
    ls: Dict[str, Any] = dict(meta.get("lead_scoring") or {}) if isinstance(meta.get("lead_scoring"), dict) else {}
    ls["applied_signals"] = sorted(applied_signals)
    meta["lead_scoring"] = ls
    return meta
