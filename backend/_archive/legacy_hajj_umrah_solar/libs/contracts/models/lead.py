"""Lead service ORM models (Hajj & Umrah CRM)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum as PyEnum
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from .package_catalog import HotelRoomType, HotelSharingType

if TYPE_CHECKING:
    from .tenant import User


class LeadPipelineStatus(str, PyEnum):
    NEW = "new"
    QUOTATION_DRAFT = "quotation_draft"
    QUOTATION_SHARED = "quotation_shared"
    INVOICE_GENERATED = "invoice_generated"
    WON = "won"
    NOT_INTERESTED = "not_interested"
    NOT_RESPONDING = "not_responding"
    LOST = "lost"


class LeadSource(str, PyEnum):
    WHATSAPP = "whatsapp"
    FACEBOOK = "facebook"
    WEBSITE = "website"
    G_ADS = "g_ads"
    REFERRAL = "referral"
    OTHER = "other"


class LeadActiveStatus(str, PyEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class LeadType(str, PyEnum):
    CUSTOM_UMRAH = "custom_umrah"
    UMRAH_PACKAGE = "umrah_package"
    HAJJ = "hajj"
    FLIGHT = "flight"
    TRANSPORTATION = "transportation"
    VISAS = "visas"
    ZIYARAT = "ziyarat"
    HOTEL = "hotel"


class LeadTravelType(str, PyEnum):
    UMRAH = "umrah"
    HAJJ = "hajj"


class LeadFlightType(str, PyEnum):
    ONE_WAY = "one_way"
    RETURN = "return"
    MULTI_CITY = "multi_city"


class LeadFlightCabinClass(str, PyEnum):
    ECONOMY = "economy"
    PREMIUM_ECONOMY = "premium_economy"
    BUSINESS = "business"
    FIRST = "first"


class LeadFlightQuoteStatus(str, PyEnum):
    INQUIRY = "inquiry"
    BOOKING = "booking"
    ISSUED = "issued"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class LeadFlightSupplierType(str, PyEnum):
    SELF = "self"
    VENDOR = "vendor"


class LeadFlightAirline(str, PyEnum):
    AIRBLUE = "airblue"
    FLY_JINNAH = "fly_jinnah"
    AIRSIAL = "airsial"
    SAUDI_AIRLINE = "saudi_airline"
    FLYNAS = "flynas"
    PIA = "pia"
    QATAR_AIRWAYS = "qatar_airways"
    EMIRATES = "emirates"
    ETIHAD = "etihad"
    AZERBAIJAN = "azerbaijan"
    TURKISH_AIRLINE = "turkish_airline"
    CHINA_SOUTHERN = "china_southern"
    BATIK_AIR = "batik_air"
    THAI_AIRWAYS = "thai_airways"
    MALAYSIA_AIRLINES = "malaysia_airlines"
    BRITISH_AIRWAYS = "british_airways"
    LUFTHANSA = "lufthansa"
    AIR_FRANCE = "air_france"
    KLM = "klm"
    OMAN_AIR = "oman_air"
    KUWAIT_AIRWAYS = "kuwait_airways"
    EGYPT_AIR = "egypt_air"
    GULF_AIR = "gulf_air"
    ROYAL_JORDANIAN = "royal_jordanian"
    FLYDUBAI = "flydubai"
    PEGASUS = "pegasus"
    OTHER = "other"


class LeadPackageCategory(str, PyEnum):
    STAR_5 = "star_5"
    STAR_4 = "star_4"
    STAR_3 = "star_3"
    STAR_2 = "star_2"
    ECONOMY = "economy"
    SHARING = "sharing"


class LeadVisaTransportOption(str, PyEnum):
    WITH_TRANSPORT = "with_transport"
    WITHOUT_TRANSPORT = "without_transport"


class LeadTransportType(str, PyEnum):
    PRIVATE = "private"
    SHARING = "sharing"
    MINISTRY = "ministry"


class LeadActivityEventType(str, PyEnum):
    LEAD_CREATED = "lead_created"
    PACKAGE_GENERATED = "package_generated"
    PACKAGE_UPDATED = "package_updated"
    NOTE_ADDED = "note_added"
    TASK_CREATED = "task_created"
    PIPELINE_STATUS_CHANGED = "pipeline_status_changed"
    USER_ASSIGNED = "user_assigned"


class LeadTaskStatus(str, PyEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class LeadTagName(str, PyEnum):
    GROUP_BOOKING = "group_booking"
    RAMADAN = "ramadan"
    REPEAT_CUSTOMER = "repeat_customer"
    VIP = "vip"
    HIGH_PRIORITY = "high_priority"
    WINDOW_SHOPPING = "window_shopping"
    SERIOUS_BUYERS = "serious_buyers"


class LeadDocumentType(str, PyEnum):
    QUOTATION = "quotation"
    INVOICE = "invoice"
    PAYMENT_PROOF = "payment_proof"
    PASSPORT = "passport"
    VISAS = "visas"
    ITINERARY = "itinerary"
    BOOKING_VOUCHERS = "booking_vouchers"
    OTHER = "other"


def _enum_values(enum_cls: type[PyEnum]) -> list[str]:
    return [member.value for member in enum_cls]


class Lead(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Core lead record with customer info and pipeline state."""

    __tablename__ = "leads"

    lead_number: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    pipeline_status: Mapped[LeadPipelineStatus] = mapped_column(
        Enum(
            LeadPipelineStatus,
            name="lead_pipeline_status",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadPipelineStatus.NEW.value,
        index=True,
    )
    assigned_user: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source: Mapped[LeadSource] = mapped_column(
        Enum(
            LeadSource,
            name="lead_source",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadSource.OTHER.value,
    )
    active_status: Mapped[LeadActiveStatus] = mapped_column(
        Enum(
            LeadActiveStatus,
            name="lead_active_status",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadActiveStatus.ACTIVE.value,
    )
    lead_type: Mapped[LeadType] = mapped_column(
        Enum(
            LeadType,
            name="lead_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadType.CUSTOM_UMRAH.value,
    )
    won_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    lost_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    travel_requests: Mapped[list["LeadTravelRequest"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    flight_requests: Mapped[list["LeadFlightRequest"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    flight_quotes: Mapped[list["LeadFlightQuote"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    visa_requests: Mapped[list["LeadVisaRequest"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    visa_quotes: Mapped[list["LeadVisaQuote"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    transport_requests: Mapped[list["LeadTransportRequest"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    transport_quotes: Mapped[list["LeadTransportQuote"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    ziyarat_requests: Mapped[list["LeadZiyaratRequest"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    ziyarat_quotes: Mapped[list["LeadZiyaratQuote"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    activities: Mapped[list["LeadActivity"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    notes: Mapped[list["LeadNote"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    tasks: Mapped[list["LeadTask"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    tag_mappings: Mapped[list["LeadTagMap"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    pipeline_history: Mapped[list["LeadPipelineStatusHistory"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    documents: Mapped[list["LeadDocument"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "lead_number", name="uq_leads_tenant_lead_number"),
        Index("ix_leads_tenant_phone", "tenant_id", "phone"),
        Index("ix_leads_tenant_email", "tenant_id", "email"),
        Index("ix_leads_tenant_created_at", "tenant_id", "created_at"),
        Index("ix_leads_tenant_pipeline_status", "tenant_id", "pipeline_status"),
        Index("ix_leads_tenant_assigned_user", "tenant_id", "assigned_user"),
        Index("ix_leads_tenant_lead_type", "tenant_id", "lead_type"),
    )


class LeadTravelRequest(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Travel requirements captured during lead qualification."""

    __tablename__ = "lead_travel_requests"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    travel_type: Mapped[LeadTravelType] = mapped_column(
        Enum(
            LeadTravelType,
            name="lead_travel_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
    )
    departure_city: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    expected_departure_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expected_return_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    total_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    days_in_makkah: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    days_in_medinah: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    adults: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    children: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    infants: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    passengers: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    preferred_package_category: Mapped[Optional[LeadPackageCategory]] = mapped_column(
        Enum(
            LeadPackageCategory,
            name="lead_package_category",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=True,
    )
    budget: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    flexible_dates: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    special_requirements: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    visa_transport_option: Mapped[LeadVisaTransportOption] = mapped_column(
        Enum(
            LeadVisaTransportOption,
            name="travel_query_visa_transport_option",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=False,
        server_default=LeadVisaTransportOption.WITHOUT_TRANSPORT.value,
    )
    include_hotels: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
    )
    include_flights: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
    )
    include_visas: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
    )
    include_transport: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    transport_type: Mapped[Optional[LeadTransportType]] = mapped_column(
        Enum(
            LeadTransportType,
            name="package_calculation_transport_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    transport_vehicle_catalog_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    transport_route_codes: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    transport_route_selections: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    include_ziyarat: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    ziyarat_selections: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    stay_legs: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    room_type: Mapped[Optional[HotelRoomType]] = mapped_column(
        Enum(
            HotelRoomType,
            name="hotel_room_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    sharing_type: Mapped[Optional[HotelSharingType]] = mapped_column(
        Enum(
            HotelSharingType,
            name="hotel_sharing_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )

    lead: Mapped["Lead"] = relationship(back_populates="travel_requests")

    __table_args__ = (Index("ix_lead_travel_requests_tenant_lead", "tenant_id", "lead_id"),)


class LeadFlightRequest(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Standalone flight inquiry captured on the lead Query tab."""

    __tablename__ = "lead_flight_requests"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    adults: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    children: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    infants: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    flight_type: Mapped[LeadFlightType] = mapped_column(
        Enum(
            LeadFlightType,
            name="lead_flight_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadFlightType.ONE_WAY.value,
    )
    cabin_class: Mapped[LeadFlightCabinClass] = mapped_column(
        Enum(
            LeadFlightCabinClass,
            name="lead_flight_cabin_class",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadFlightCabinClass.ECONOMY.value,
    )
    routes: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    route_summary: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)

    lead: Mapped["Lead"] = relationship(back_populates="flight_requests")
    quotes: Mapped[list["LeadFlightQuote"]] = relationship(
        back_populates="flight_request",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_lead_flight_requests_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_flight_requests_tenant_type", "tenant_id", "flight_type"),
        Index("ix_lead_flight_requests_routes", "routes", postgresql_using="gin"),
    )


class LeadFlightQuote(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Priced flight quote / booking for a lead inquiry (not a package workspace)."""

    __tablename__ = "lead_flight_quotes"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    flight_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lead_flight_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    flight_template_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    airline: Mapped[Optional[LeadFlightAirline]] = mapped_column(
        Enum(
            LeadFlightAirline,
            name="lead_flight_airline",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=True,
    )
    airline_other: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    pnr: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    booking_expiry: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[LeadFlightQuoteStatus] = mapped_column(
        Enum(
            LeadFlightQuoteStatus,
            name="lead_flight_quote_status",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadFlightQuoteStatus.INQUIRY.value,
    )
    supplier_type: Mapped[LeadFlightSupplierType] = mapped_column(
        Enum(
            LeadFlightSupplierType,
            name="lead_flight_supplier_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadFlightSupplierType.SELF.value,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="PKR")
    conversion_rates: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="{}",
    )
    adult_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    adult_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    adult_selling: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    child_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    child_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    child_selling: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    infant_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    infant_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    infant_selling: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    passengers: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )

    lead: Mapped["Lead"] = relationship(back_populates="flight_quotes")
    flight_request: Mapped["LeadFlightRequest"] = relationship(back_populates="quotes")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "flight_request_id",
            name="uq_lead_flight_quotes_tenant_request",
        ),
        Index("ix_lead_flight_quotes_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_flight_quotes_tenant_status", "tenant_id", "status"),
        Index("ix_lead_flight_quotes_tenant_pnr", "tenant_id", "pnr"),
    )


class LeadVisaRequest(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Standalone visa inquiry captured on the lead Query tab."""

    __tablename__ = "lead_visa_requests"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    visa_product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("visa_products.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    visa_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    adults: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    children: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    infants: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    lead: Mapped["Lead"] = relationship(back_populates="visa_requests")
    quotes: Mapped[list["LeadVisaQuote"]] = relationship(
        back_populates="visa_request",
        cascade="all, delete-orphan",
    )

    __table_args__ = (Index("ix_lead_visa_requests_tenant_lead", "tenant_id", "lead_id"),)


class LeadVisaQuote(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Priced visa quote for a lead inquiry (not a package workspace)."""

    __tablename__ = "lead_visa_quotes"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    visa_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lead_visa_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    visa_product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("visa_products.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    visa_rate_rule_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("visa_rate_rules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    visa_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="SAR")
    conversion_rates: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="{}",
    )
    adult_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    adult_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    adult_selling: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    child_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    child_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    child_selling: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    infant_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    infant_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    infant_selling: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    passengers: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )

    lead: Mapped["Lead"] = relationship(back_populates="visa_quotes")
    visa_request: Mapped["LeadVisaRequest"] = relationship(back_populates="quotes")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "visa_request_id",
            name="uq_lead_visa_quotes_tenant_request",
        ),
        Index("ix_lead_visa_quotes_tenant_lead", "tenant_id", "lead_id"),
    )


class LeadTransportRequest(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Standalone transportation inquiry captured on the lead Query tab."""

    __tablename__ = "lead_transport_requests"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_catalog_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transport_catalog.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    vehicle_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    adults: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    children: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    infants: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    route_codes: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )

    lead: Mapped["Lead"] = relationship(back_populates="transport_requests")
    quotes: Mapped[list["LeadTransportQuote"]] = relationship(
        back_populates="transport_request",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_lead_transport_requests_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_transport_requests_routes", "route_codes", postgresql_using="gin"),
    )


class LeadTransportQuote(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Priced transportation quote for a lead inquiry (not a package workspace)."""

    __tablename__ = "lead_transport_quotes"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transport_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lead_transport_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_catalog_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transport_catalog.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    vehicle_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="SAR")
    conversion_rates: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="{}",
    )
    lines: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    passengers: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )

    lead: Mapped["Lead"] = relationship(back_populates="transport_quotes")
    transport_request: Mapped["LeadTransportRequest"] = relationship(back_populates="quotes")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "transport_request_id",
            name="uq_lead_transport_quotes_tenant_request",
        ),
        Index("ix_lead_transport_quotes_tenant_lead", "tenant_id", "lead_id"),
    )


class LeadZiyaratRequest(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Standalone ziyarat inquiry captured on the lead Query tab."""

    __tablename__ = "lead_ziyarat_requests"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_type: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    passengers: Mapped[int] = mapped_column(Integer, nullable=False, server_default="7")
    place_codes: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )

    lead: Mapped["Lead"] = relationship(back_populates="ziyarat_requests")
    quotes: Mapped[list["LeadZiyaratQuote"]] = relationship(
        back_populates="ziyarat_request",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_lead_ziyarat_requests_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_ziyarat_requests_places", "place_codes", postgresql_using="gin"),
    )


class LeadZiyaratQuote(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Priced ziyarat quote for a lead inquiry (not a package workspace)."""

    __tablename__ = "lead_ziyarat_quotes"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ziyarat_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lead_ziyarat_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    vehicle_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="SAR")
    conversion_rates: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="{}",
    )
    lines: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    passengers: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )

    lead: Mapped["Lead"] = relationship(back_populates="ziyarat_quotes")
    ziyarat_request: Mapped["LeadZiyaratRequest"] = relationship(back_populates="quotes")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "ziyarat_request_id",
            name="uq_lead_ziyarat_quotes_tenant_request",
        ),
        Index("ix_lead_ziyarat_quotes_tenant_lead", "tenant_id", "lead_id"),
    )


class LeadActivity(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Immutable activity log for lead lifecycle events."""

    __tablename__ = "lead_activities"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[LeadActivityEventType] = mapped_column(
        Enum(
            LeadActivityEventType,
            name="lead_activity_event_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    metadata_: Mapped[Optional[dict[str, Any]]] = mapped_column(
        "metadata",
        JSONB,
        nullable=True,
    )

    lead: Mapped["Lead"] = relationship(back_populates="activities")

    __table_args__ = (
        Index("ix_lead_activities_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_activities_tenant_created_at", "tenant_id", "created_at"),
    )


class LeadNote(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Internal notes attached to a lead."""

    __tablename__ = "lead_notes"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # DB column is ``body`` (notes microservice); attribute kept as ``note``
    # for the leads service API / ORM call sites.
    note: Mapped[str] = mapped_column("body", Text, nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    lead: Mapped["Lead"] = relationship(back_populates="notes")

    __table_args__ = (
        Index("ix_lead_notes_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_notes_tenant_created_at", "tenant_id", "created_at"),
    )


class LeadTask(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Follow-up tasks for sales agents."""

    __tablename__ = "lead_tasks"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    task_due_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    task_status: Mapped[LeadTaskStatus] = mapped_column(
        Enum(
            LeadTaskStatus,
            name="lead_task_status",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=LeadTaskStatus.PENDING.value,
        index=True,
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    lead: Mapped["Lead"] = relationship(back_populates="tasks")

    __table_args__ = (
        Index("ix_lead_tasks_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_tasks_tenant_due_date", "tenant_id", "task_due_date"),
        Index("ix_lead_tasks_tenant_status", "tenant_id", "task_status"),
    )


class LeadTag(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Tenant-scoped tag catalog for lead classification."""

    __tablename__ = "lead_tags"

    tag: Mapped[LeadTagName] = mapped_column(
        Enum(
            LeadTagName,
            name="lead_tag_name",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    tag_mappings: Mapped[list["LeadTagMap"]] = relationship(
        back_populates="tag",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "tag", name="uq_lead_tags_tenant_tag"),
        Index("ix_lead_tags_tenant_tag", "tenant_id", "tag"),
    )


class LeadTagMap(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Many-to-many association between leads and tags."""

    __tablename__ = "lead_tag_map"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lead_tags.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    lead: Mapped["Lead"] = relationship(back_populates="tag_mappings")
    tag: Mapped["LeadTag"] = relationship(back_populates="tag_mappings")

    __table_args__ = (
        UniqueConstraint("lead_id", "tag_id", name="uq_lead_tag_map_lead_tag"),
        Index("ix_lead_tag_map_tenant_lead", "tenant_id", "lead_id"),
    )


class LeadPipelineStatusHistory(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Audit trail of pipeline status transitions."""

    __tablename__ = "lead_pipeline_status_history"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pipeline_status: Mapped[LeadPipelineStatus] = mapped_column(
        Enum(
            LeadPipelineStatus,
            name="lead_pipeline_status",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=False,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    lead: Mapped["Lead"] = relationship(back_populates="pipeline_history")

    __table_args__ = (
        Index(
            "ix_lead_pipeline_history_tenant_lead",
            "tenant_id",
            "lead_id",
        ),
        Index(
            "ix_lead_pipeline_history_tenant_updated_at",
            "tenant_id",
            "updated_at",
        ),
    )


class LeadDocument(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Document metadata for files stored in object storage."""

    __tablename__ = "lead_documents"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_type: Mapped[LeadDocumentType] = mapped_column(
        Enum(
            LeadDocumentType,
            name="lead_document_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    document_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    uploaded_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    lead: Mapped["Lead"] = relationship(back_populates="documents")

    __table_args__ = (
        Index("ix_lead_documents_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_lead_documents_tenant_type", "tenant_id", "document_type"),
    )
