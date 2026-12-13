"""
Industry playbook registry — Study Visa (Phase 1) immigration vertical.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from backend.libs.strix.domain.sales_script_models import SalesScript, parse_sales_script
from backend.libs.strix.services.industry_playbooks.study_visa import STUDY_VISA_PLAYBOOK

STUDY_VISA_INDUSTRY_KEY = "study_visa"
IMMIGRATION_INDUSTRY_KEY = STUDY_VISA_INDUSTRY_KEY
IMMIGRATION_TENANT_INDUSTRY_LABEL = "immigration"


class IndustryPlaybookSeedRow(TypedDict):
    """Row shape for Alembic seed migration."""

    industry_key: str
    display_name: str
    playbook: Dict[str, Any]


INDUSTRY_PLAYBOOK_RAW: Dict[str, Dict[str, Any]] = {
    STUDY_VISA_INDUSTRY_KEY: STUDY_VISA_PLAYBOOK,
}

INDUSTRY_PLAYBOOKS: Dict[str, SalesScript] = {}
for _key, _raw in INDUSTRY_PLAYBOOK_RAW.items():
    _parsed = parse_sales_script(_raw)
    if _parsed is not None:
        INDUSTRY_PLAYBOOKS[_key] = _parsed

INDUSTRY_PLAYBOOK_DISPLAY_NAMES: Dict[str, str] = {
    STUDY_VISA_INDUSTRY_KEY: "Study Visa",
}

TENANT_INDUSTRY_TO_PLAYBOOK_KEY: Dict[str, str] = {
    IMMIGRATION_TENANT_INDUSTRY_LABEL: STUDY_VISA_INDUSTRY_KEY,
    "Immigration & Visa": STUDY_VISA_INDUSTRY_KEY,
    "immigration_visa": STUDY_VISA_INDUSTRY_KEY,
}

DEFAULT_INDUSTRY_KEY = STUDY_VISA_INDUSTRY_KEY


def get_playbook(industry_key: str) -> Optional[Dict[str, Any]]:
    """Return in-code playbook dict for ``industry_key``, or None."""
    key = (industry_key or "").strip().lower()
    if key == "immigration_visa":
        key = STUDY_VISA_INDUSTRY_KEY
    script = INDUSTRY_PLAYBOOKS.get(key)
    if script is None:
        return None
    return script.model_dump(mode="json")


def get_playbook_model(industry_key: str) -> Optional[SalesScript]:
    """Return validated ``SalesScript`` for ``industry_key``, or None."""
    key = (industry_key or "").strip().lower()
    if key == "immigration_visa":
        key = STUDY_VISA_INDUSTRY_KEY
    return INDUSTRY_PLAYBOOKS.get(key)


def resolve_industry_key(tenant_industry: Optional[str]) -> str:
    """Map ``tenants.tenant_industry`` enum label to playbook slug."""
    if not tenant_industry:
        return DEFAULT_INDUSTRY_KEY
    mapped = TENANT_INDUSTRY_TO_PLAYBOOK_KEY.get(tenant_industry.strip())
    if mapped:
        return mapped
    normalized = tenant_industry.strip().lower().replace(" ", "_").replace("&", "").replace("__", "_")
    if normalized == "immigration_visa":
        return STUDY_VISA_INDUSTRY_KEY
    if get_playbook(normalized):
        return normalized
    return DEFAULT_INDUSTRY_KEY


def get_seed_rows() -> List[IndustryPlaybookSeedRow]:
    """Rows for Alembic industry playbook seed migrations."""
    rows: List[IndustryPlaybookSeedRow] = []
    for key, playbook in INDUSTRY_PLAYBOOK_RAW.items():
        rows.append(
            {
                "industry_key": key,
                "display_name": INDUSTRY_PLAYBOOK_DISPLAY_NAMES.get(
                    key, key.replace("_", " ").title()
                ),
                "playbook": playbook,
            }
        )
    return rows
