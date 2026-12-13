"""Replace a rejected reply with the safe sentence for the customer's language."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.guardrails.policy import violations
from backend.services.chatbot.src.domain.enums import ConversationLanguage

CALCULATOR_APOLOGY: dict[str, str] = {
    ConversationLanguage.ROMAN_URDU.value: (
        "Ji, package calculation mein temporary issue aa raha hai. "
        "Main aapki request save kar deta hoon aur team aapko confirm kar degi."
    ),
    ConversationLanguage.URDU.value: (
        "جی، پیکج کیلکولیشن میں عارضی مسئلہ آ رہا ہے۔ "
        "میں آپ کی درخواست محفوظ کر لیتا ہوں اور ٹیم آپ کو کنفرم کر دے گی۔"
    ),
    ConversationLanguage.ENGLISH.value: (
        "There is a temporary issue calculating the package. "
        "I am saving your request and the team will confirm it with you."
    ),
}

SAFE_REPLY: dict[str, str] = {
    ConversationLanguage.ROMAN_URDU.value: (
        "Ji, main sirf confirmed detail share kar sakta hoon. "
        "Aap agla detail bata dein."
    ),
    ConversationLanguage.URDU.value: (
        "جی، میں صرف تصدیق شدہ تفصیل بتا سکتا ہوں۔ براہ کرم اگلی تفصیل بتائیں۔"
    ),
    ConversationLanguage.ENGLISH.value: (
        "I can only share confirmed details. Please tell me the next detail."
    ),
}


def is_calculator_failure(tool_result: dict[str, Any] | None) -> bool:
    """True when the calculator tool failed and the customer needs the apology."""
    if not isinstance(tool_result, dict) or tool_result.get("success") is not False:
        return False
    data = tool_result.get("data")
    if not isinstance(data, dict):
        return False
    return data.get("error_code") == "calculator_unavailable"


def approved_reply(
    candidate: str | None,
    *,
    language: str,
    tool_result: dict[str, Any] | None,
) -> str:
    """Return the candidate, or the safe sentence when the policy rejects it."""
    if is_calculator_failure(tool_result):
        return CALCULATOR_APOLOGY[language]
    if not candidate or violations(candidate, tool_result):
        return SAFE_REPLY[language]
    return candidate
