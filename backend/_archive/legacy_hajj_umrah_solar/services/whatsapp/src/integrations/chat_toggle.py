"""Chat-header toggle writes the bot flag and the matching conversation status.

The qualification row is not updated. Turning the bot on resumes the inquiry
that was already stored.
"""

from __future__ import annotations

from backend.services.chatbot.src.core.handoff.models import next_conversation_status

LOOKUP_CONVERSATION = """
SELECT id, status
FROM chatbot_conversations
WHERE tenant_id = %s AND phone_number = %s
ORDER BY updated_at DESC
LIMIT 1
"""

STATUS_UPDATE = """
UPDATE chatbot_conversations
SET status = %s, updated_at = NOW()
WHERE id = %s AND tenant_id = %s
"""

WORKFLOW_RESUME = """
UPDATE chatbot_workflow_executions
SET status = 'running', pause_reason = NULL, updated_at = NOW()
WHERE tenant_id = %s
  AND conversation_id = %s
  AND status = 'paused'
"""


def conversation_status_after_toggle(
    is_active: bool, current: str | None
) -> str | None:
    """Status to store after the header toggle. None when there is no conversation."""
    return next_conversation_status(is_active, current)
