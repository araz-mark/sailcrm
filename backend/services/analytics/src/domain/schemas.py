"""Request contracts for the public tracking collector.

The only caller is ``website/assets/js/track.js``. It posts a plain-string body
(``text/plain``) so ``navigator.sendBeacon`` can deliver it without a CORS
preflight; the gateway's ``BeaconBodyMiddleware`` relabels those two paths as
``application/json`` before routing so FastAPI parses them as JSON.

Every field here is bounded. Nothing in this module trusts a length, a
timestamp or a click identifier that reaches it from a browser: the service
clamps and normalises before writing, and the values that survive are the ones
the analytics tables are sized for.

``extra="ignore"`` throughout: an older cached ``track.js`` must keep working
after a deploy, and dropping a field it sends is safer than a 422 the beacon
cannot read.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

# One beacon carries at most this many events (``track.js`` flushes at 20).
MAX_EVENTS_PER_BATCH = 20


class TrackingConsentFlags(BaseModel):
    """The four Consent Mode v2 buckets, as the script stores them."""

    model_config = ConfigDict(extra="ignore")

    analytics: bool = False
    ads_storage: bool = False
    ad_user_data: bool = False
    ad_personalization: bool = False


class TrackingDevice(BaseModel):
    """Coarse client facts; no fingerprinting fields are accepted."""

    model_config = ConfigDict(extra="ignore")

    type: Optional[str] = Field(None, max_length=24)
    browser: Optional[str] = Field(None, max_length=80)
    os: Optional[str] = Field(None, max_length=80)
    screen_w: Optional[int] = Field(None, ge=0, le=100_000)
    screen_h: Optional[int] = Field(None, ge=0, le=100_000)
    dpr: Optional[float] = Field(None, ge=0, le=100)


class TrackingPage(BaseModel):
    """Where the batch was sent from (also used by the consent record)."""

    model_config = ConfigDict(extra="ignore")

    path: str = Field("/", max_length=512)
    url: Optional[str] = Field(None, max_length=2048)
    title: Optional[str] = Field(None, max_length=500)
    referrer: Optional[str] = Field(None, max_length=2048)


class TrackingLanding(BaseModel):
    """The session's first URL plus its marketing parameters.

    Written by the inline bootstrap in ``_head.html`` before GTM runs: the site
    is multi-page, so the query string is gone by the next navigation and this
    record is the only place a click id survives.
    """

    model_config = ConfigDict(extra="ignore")

    url: Optional[str] = Field(None, max_length=2048)
    ref: Optional[str] = Field(None, max_length=2048)
    ts: Optional[int] = None

    # Google Ads: ``gbraid``/``wbraid`` replace ``gclid`` for iOS and
    # consent-restricted traffic, so all three are kept separately.
    gclid: Optional[str] = Field(None, max_length=2048)
    gbraid: Optional[str] = Field(None, max_length=2048)
    wbraid: Optional[str] = Field(None, max_length=2048)
    gad_source: Optional[str] = Field(None, max_length=80)

    fbclid: Optional[str] = Field(None, max_length=2048)

    utm_source: Optional[str] = Field(None, max_length=255)
    utm_medium: Optional[str] = Field(None, max_length=255)
    utm_campaign: Optional[str] = Field(None, max_length=500)
    utm_id: Optional[str] = Field(None, max_length=255)
    utm_term: Optional[str] = Field(None, max_length=255)
    utm_content: Optional[str] = Field(None, max_length=255)


class TrackingEventIn(BaseModel):
    """One queued fact: a page view or a named behavioural event.

    A ``page_view`` is upserted on its client-generated ``id``, so a later
    batch can close the same row with ``ended_at``/durations (v1.1) without the
    server having to hand the id back.
    """

    model_config = ConfigDict(extra="ignore")

    type: Literal["page_view", "event"]

    # page_view
    id: Optional[UUID] = None
    path: Optional[str] = Field(None, max_length=512)
    url: Optional[str] = Field(None, max_length=2048)
    title: Optional[str] = Field(None, max_length=500)
    referrer: Optional[str] = Field(None, max_length=2048)
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    active_duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    max_scroll_pct: Optional[int] = Field(None, ge=0, le=100)

    # event
    name: Optional[str] = Field(None, max_length=100)
    occurred_at: Optional[datetime] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


class TrackingCollectRequest(BaseModel):
    """One flushed batch."""

    model_config = ConfigDict(extra="ignore")

    site: str = Field("sial", max_length=40)
    version: Optional[str] = Field(None, max_length=20)
    sent_at: Optional[datetime] = None

    visitor_id: UUID
    session_id: UUID
    page_view_id: Optional[UUID] = None

    consent: TrackingConsentFlags
    device: Optional[TrackingDevice] = None
    page: TrackingPage = Field(default_factory=TrackingPage)
    landing: Optional[TrackingLanding] = None

    events: List[TrackingEventIn] = Field(
        default_factory=list, max_length=MAX_EVENTS_PER_BATCH
    )


class ConsentRecordRequest(BaseModel):
    """One consent decision, including a withdrawal.

    A rejection is recorded with no ids: the row is the proof the question was
    asked and answered, which is exactly what the nullable columns are for.
    """

    model_config = ConfigDict(extra="ignore")

    site: str = Field("sial", max_length=40)
    version: Optional[str] = Field(None, max_length=20)
    source: str = Field("sialtrack", max_length=80)
    notice_version: Optional[str] = Field(None, max_length=80)
    recorded_at: Optional[datetime] = None

    analytics_allowed: bool = False
    personalization_allowed: bool = False
    ads_storage_allowed: bool = False
    ad_user_data_allowed: bool = False
    ad_personalization_allowed: bool = False

    visitor_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    page: Optional[TrackingPage] = None
