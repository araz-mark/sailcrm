"""Reject prices, package names, and internal details the tool did not return."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

_MONEY_KEYS = frozenset(
    {
        "total",
        "price",
        "price_double",
        "price_triple",
        "price_quad",
        "price_quint",
        "price_sharing",
        "selling_price",
        "purchase_price",
    }
)
_CURRENCY_AMOUNT = re.compile(
    r"(?i)(?:(?:pkr|sar|usd|aed|rs\.?|rupees?|riyals?|\$|₨)\s*)"
    r"(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*"
    r"(?:pkr|sar|usd|aed|rs\.?|rupees?|riyals?)"
)
_QUOTED_NAME = re.compile(r"[\"“']([^\"“”']{2,80})[\"”']")
_LEAKS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Traceback \(most recent call last\)", re.IGNORECASE),
    re.compile(r"\bSELECT\s+[\w*,\s]+\s+FROM\s+\w+", re.IGNORECASE),
    re.compile(r"\bINSERT\s+INTO\b", re.IGNORECASE),
    re.compile(r"\bUPDATE\s+\w+\s+SET\b", re.IGNORECASE),
    re.compile(r"PackageCalculation", re.IGNORECASE),
    re.compile(r"\bapi/v1\b", re.IGNORECASE),
    re.compile(r"https?://", re.IGNORECASE),
    re.compile(r"\blocalhost\b", re.IGNORECASE),
    re.compile(r"sqlalchemy", re.IGNORECASE),
    re.compile(
        r"\b(?:calculator|workspace|leads)\s+service\b",
        re.IGNORECASE,
    ),
)


def violations(reply: str, tool_result: dict[str, Any] | None) -> tuple[str, ...]:
    """Names of the checks this reply failed. An empty tuple means the reply may be sent."""
    found: list[str] = []
    if _unexpected_amounts(reply, tool_result):
        found.append("currency_amount")
    if _unexpected_package_name(reply, tool_result):
        found.append("package_name")
    if _leaks_internal_detail(reply):
        found.append("internal_detail")
    return tuple(found)


def _unexpected_amounts(reply: str, tool_result: dict[str, Any] | None) -> bool:
    allowed = _allowed_amounts(tool_result)
    for match in _CURRENCY_AMOUNT.finditer(reply):
        raw = match.group(1) or match.group(2)
        if raw is None:
            continue
        normalized = _normalize_amount(raw)
        if normalized is None or normalized not in allowed:
            return True
    return False


def _allowed_amounts(tool_result: dict[str, Any] | None) -> set[str]:
    if not isinstance(tool_result, dict):
        return set()
    data = tool_result.get("data")
    found: set[str] = set()
    _collect_amounts(data, found)
    return found


def _collect_amounts(value: Any, found: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _MONEY_KEYS:
                normalized = _normalize_amount(item)
                if normalized is not None:
                    found.add(normalized)
            else:
                _collect_amounts(item, found)
    elif isinstance(value, list):
        for item in value:
            _collect_amounts(item, found)


def _unexpected_package_name(reply: str, tool_result: dict[str, Any] | None) -> bool:
    allowed = _allowed_package_names(tool_result)
    if allowed is None:
        return False
    allowed_folded = {name.casefold() for name in allowed}
    for match in _QUOTED_NAME.finditer(reply):
        name = match.group(1).strip()
        if name and name.casefold() not in allowed_folded:
            return True
    return False


def _allowed_package_names(tool_result: dict[str, Any] | None) -> list[str] | None:
    if not isinstance(tool_result, dict):
        return None
    data = tool_result.get("data")
    if not isinstance(data, dict) or "packages" not in data:
        return None
    packages = data.get("packages")
    if not isinstance(packages, list):
        return []
    names: list[str] = []
    for item in packages:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item["name"]))
    return names


def _leaks_internal_detail(reply: str) -> bool:
    return any(pattern.search(reply) for pattern in _LEAKS)


def _normalize_amount(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (int, float, Decimal, str)):
        return None
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if number == number.to_integral():
        return str(int(number))
    return format(number.normalize(), "f")
