"""Package service catalog ORM models — hotels, airlines, visas, transport, ziyarat."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from enum import Enum as PyEnum
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .mixins import AuditUserMixin, BaseTenantModel


class HotelCity(str, PyEnum):
    MAKKAH = "makkah"
    MADINAH = "madinah"


class HotelStarRating(str, PyEnum):
    STAR_5 = "5_star"
    STAR_4 = "4_star"
    STAR_3 = "3_star"
    STAR_2 = "2_star"
    ECONOMY = "economy"


class HotelDistanceUnit(str, PyEnum):
    METER = "meter"


class HotelMealPlan(str, PyEnum):
    ROOM_ONLY = "room_only"
    BREAKFAST = "breakfast"
    HALF_BOARD = "half_board"
    FULL_BOARD = "full_board"
    ALL_INCLUSIVE = "all_inclusive"


class HotelRoomType(str, PyEnum):
    DOUBLE = "double"
    TRIPLE = "triple"
    QUAD = "quad"
    QUINT = "quint"
    SIX_BED = "six_bed"
    SEVEN_BED = "seven_bed"


class HotelSharingType(str, PyEnum):
    PRIVATE = "private"
    SHARING = "sharing"


class FlightRouteType(str, PyEnum):
    DIRECT = "direct"
    ONE_STOP = "one_stop"
    TWO_STOP = "two_stop"


class FlightTravelType(str, PyEnum):
    UMRAH = "umrah"
    HAJJ = "hajj"


class VisaType(str, PyEnum):
    UMRAH = "umrah"
    HAJJ = "hajj"
    TOURIST = "tourist"


class VisaPricingType(str, PyEnum):
    FLAT = "flat"
    PASSENGER_COUNT = "passenger_count"


class VisaTransportRequirement(str, PyEnum):
    ANY = "any"
    WITH_TRANSPORT = "with_transport"
    WITHOUT_TRANSPORT = "without_transport"


class VehicleCategory(str, PyEnum):
    PRIVATE = "private"
    SHARED = "shared"
    MINISTRY_APPROVED = "ministry_approved"


class TransportType(str, PyEnum):
    MINISTRY_APPROVED = "ministry_approved"
    PRIVATE = "private"
    SHARING = "sharing"


class ZiyaratCity(str, PyEnum):
    MAKKAH = "makkah"
    MADINAH = "madinah"
    OTHER = "other"


class ZiyaratVehicleType(str, PyEnum):
    SEDAN = "sedan"
    GMC = "gmc"
    STARIA_H1 = "staria_h1"
    HIACE = "hiace"
    COASTER = "coaster"
    BUS = "bus"


def _enum_values(enum_cls: type[PyEnum]) -> list[str]:
    return [member.value for member in enum_cls]


class Hotel(Base, BaseTenantModel, AuditUserMixin):
    """Master hotel catalog — descriptive data only, no pricing."""

    __tablename__ = "hotels"

    hotel_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    city: Mapped[HotelCity] = mapped_column(
        Enum(
            HotelCity,
            name="hotel_city",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    star_rating: Mapped[HotelStarRating] = mapped_column(
        Enum(
            HotelStarRating,
            name="hotel_star_rating",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    distance_from_haram: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    distance_unit: Mapped[HotelDistanceUnit] = mapped_column(
        Enum(
            HotelDistanceUnit,
            name="hotel_distance_unit",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=HotelDistanceUnit.METER.value,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    meal_plan: Mapped[Optional[HotelMealPlan]] = mapped_column(
        Enum(
            HotelMealPlan,
            name="hotel_meal_plan",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=True,
    )
    room_types: Mapped[Optional[list[Any]]] = mapped_column(JSONB, nullable=True)
    haram_view: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    has_shuttle: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    hotel_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    latitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 7), nullable=True)
    longitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 7), nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    rates: Mapped[list["HotelRate"]] = relationship(
        back_populates="hotel",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "hotel_name",
            "city",
            name="uq_hotels_tenant_name_city",
        ),
        Index("ix_hotels_tenant_city_star_rating", "tenant_id", "city", "star_rating"),
        Index("ix_hotels_tenant_active", "tenant_id", "active"),
    )


class HotelRate(Base, BaseTenantModel, AuditUserMixin):
    """Seasonal pricing for a hotel — one hotel has many rate rows."""

    __tablename__ = "hotel_rates"

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("hotels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    season_name: Mapped[str] = mapped_column(String(128), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    valid_to: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    room_type: Mapped[HotelRoomType] = mapped_column(
        Enum(
            HotelRoomType,
            name="hotel_room_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    sharing_type: Mapped[Optional[HotelSharingType]] = mapped_column(
        Enum(
            HotelSharingType,
            name="hotel_sharing_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=True,
    )
    meal_plan: Mapped[Optional[HotelMealPlan]] = mapped_column(
        Enum(
            HotelMealPlan,
            name="hotel_meal_plan",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
        index=True,
    )
    extra_bed_charge: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    purchase_cost_per_night: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        server_default="SAR",
    )
    available_rooms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    hotel: Mapped["Hotel"] = relationship(back_populates="rates")

    __table_args__ = (
        CheckConstraint("valid_to >= valid_from", name="ck_hotel_rates_valid_date_range"),
        CheckConstraint(
            "purchase_cost_per_night >= 0",
            name="ck_hotel_rates_cost_non_negative",
        ),
        CheckConstraint(
            "extra_bed_charge IS NULL OR extra_bed_charge >= 0",
            name="ck_hotel_rates_extra_bed_non_negative",
        ),
        Index("ix_hotel_rates_tenant_hotel", "tenant_id", "hotel_id"),
        Index(
            "ix_hotel_rates_tenant_valid_range",
            "tenant_id",
            "valid_from",
            "valid_to",
        ),
        Index("ix_hotel_rates_tenant_room_type", "tenant_id", "room_type"),
        Index("ix_hotel_rates_tenant_meal_plan", "tenant_id", "meal_plan"),
        Index("ix_hotel_rates_tenant_active", "tenant_id", "active"),
        Index(
            "ix_hotel_rates_tenant_cost_room",
            "tenant_id",
            "purchase_cost_per_night",
            "room_type",
        ),
    )


class Airline(Base, BaseTenantModel, AuditUserMixin):
    """Master airline catalog — descriptive data only, no pricing."""

    __tablename__ = "airlines"

    airline_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    airline_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    flight_templates: Mapped[list["FlightTemplate"]] = relationship(
        back_populates="airline",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "airline_code",
            name="uq_airlines_tenant_code",
        ),
        UniqueConstraint(
            "tenant_id",
            "airline_name",
            name="uq_airlines_tenant_name",
        ),
        Index("ix_airlines_tenant_active", "tenant_id", "active"),
    )


class FlightTemplate(Base, BaseTenantModel, AuditUserMixin):
    """Estimated flight itinerary for Package Generator quotations.

    Not a confirmed booking — confirmed flights are snapshotted into
    Package Components after Ticketing confirms pricing.
    """

    __tablename__ = "flight_templates"

    airline_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("airlines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    outbound_departure_city: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
        index=True,
    )
    outbound_arrival_city: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
        index=True,
    )
    outbound_route_type: Mapped[FlightRouteType] = mapped_column(
        Enum(
            FlightRouteType,
            name="flight_route_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    estimated_outbound_duration_minutes: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    return_departure_city: Mapped[str] = mapped_column(String(8), nullable=False)
    return_arrival_city: Mapped[str] = mapped_column(String(8), nullable=False)
    return_route_type: Mapped[FlightRouteType] = mapped_column(
        Enum(
            FlightRouteType,
            name="flight_route_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=False,
    )
    estimated_return_duration_minutes: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    fare_adult: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    fare_child: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    fare_infant: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        server_default="PKR",
    )

    baggage_allowance_kg: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    meal_included: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    refundable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )

    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    travel_type: Mapped[FlightTravelType] = mapped_column(
        Enum(
            FlightTravelType,
            name="flight_travel_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    airline: Mapped["Airline"] = relationship(back_populates="flight_templates")

    __table_args__ = (
        CheckConstraint("fare_adult >= 0", name="ck_flight_templates_fare_adult"),
        CheckConstraint("fare_child >= 0", name="ck_flight_templates_fare_child"),
        CheckConstraint("fare_infant >= 0", name="ck_flight_templates_fare_infant"),
        CheckConstraint(
            "baggage_allowance_kg IS NULL OR baggage_allowance_kg >= 0",
            name="ck_flight_templates_baggage",
        ),
        Index(
            "ix_flight_templates_tenant_outbound_cities",
            "tenant_id",
            "outbound_departure_city",
            "outbound_arrival_city",
        ),
        Index(
            "ix_flight_templates_tenant_route_type",
            "tenant_id",
            "outbound_route_type",
        ),
        Index("ix_flight_templates_tenant_airline", "tenant_id", "airline_id"),
        Index("ix_flight_templates_tenant_active", "tenant_id", "active"),
        Index(
            "ix_flight_templates_tenant_fares",
            "tenant_id",
            "fare_adult",
            "fare_child",
        ),
        Index("ix_flight_templates_tenant_travel_type", "tenant_id", "travel_type"),
    )


class VisaProduct(Base, BaseTenantModel, AuditUserMixin):
    """Master visa catalog — descriptive data only, no pricing."""

    __tablename__ = "visa_products"

    visa_name: Mapped[str] = mapped_column(String(128), nullable=False)
    visa_type: Mapped[VisaType] = mapped_column(
        Enum(
            VisaType,
            name="visa_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    country: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        server_default="Saudi Arabia",
    )
    processing_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    rate_rules: Mapped[list["VisaRateRule"]] = relationship(
        back_populates="visa_product",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "visa_name",
            name="uq_visa_products_tenant_name",
        ),
        Index("ix_visa_products_tenant_active", "tenant_id", "active"),
        Index("ix_visa_products_tenant_visa_type", "tenant_id", "visa_type"),
    )


class VisaRateRule(Base, BaseTenantModel, AuditUserMixin):
    """Visa pricing rule — flat, passenger-count, or transport-based."""

    __tablename__ = "visa_rate_rules"

    visa_product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("visa_products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    rule_name: Mapped[str] = mapped_column(String(128), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    valid_to: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    pricing_type: Mapped[VisaPricingType] = mapped_column(
        Enum(
            VisaPricingType,
            name="visa_pricing_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    minimum_passengers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    maximum_passengers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    transport_requirement: Mapped[VisaTransportRequirement] = mapped_column(
        Enum(
            VisaTransportRequirement,
            name="visa_transport_requirement",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        server_default=VisaTransportRequirement.ANY.value,
        index=True,
    )
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        server_default="SAR",
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    visa_product: Mapped["VisaProduct"] = relationship(back_populates="rate_rules")

    __table_args__ = (
        CheckConstraint(
            "purchase_price >= 0",
            name="ck_visa_rate_rules_price_non_negative",
        ),
        CheckConstraint(
            "minimum_passengers IS NULL OR minimum_passengers >= 1",
            name="ck_visa_rate_rules_min_passengers",
        ),
        CheckConstraint(
            "maximum_passengers IS NULL OR minimum_passengers IS NULL "
            "OR maximum_passengers >= minimum_passengers",
            name="ck_visa_rate_rules_passenger_range",
        ),
        CheckConstraint(
            "valid_to >= valid_from",
            name="ck_visa_rate_rules_valid_date_range",
        ),
        Index("ix_visa_rate_rules_tenant_active", "tenant_id", "active"),
        Index(
            "ix_visa_rate_rules_tenant_product",
            "tenant_id",
            "visa_product_id",
        ),
        Index(
            "ix_visa_rate_rules_tenant_pricing_type",
            "tenant_id",
            "pricing_type",
        ),
        Index(
            "ix_visa_rate_rules_tenant_transport",
            "tenant_id",
            "transport_requirement",
        ),
        Index(
            "ix_visa_rate_rules_tenant_valid_range",
            "tenant_id",
            "valid_from",
            "valid_to",
        ),
    )


class TransportCatalog(Base, BaseTenantModel, AuditUserMixin):
    """Master transport vehicle catalog — descriptive data only, no pricing."""

    __tablename__ = "transport_catalog"

    vehicle_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    vehicle_category: Mapped[VehicleCategory] = mapped_column(
        Enum(
            VehicleCategory,
            name="vehicle_category",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    rates: Mapped[list["TransportRate"]] = relationship(
        back_populates="transport_catalog",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "vehicle_name",
            name="uq_transport_catalog_tenant_vehicle_name",
        ),
        Index("ix_transport_catalog_tenant_active", "tenant_id", "active"),
    )


class TransportRate(Base, BaseTenantModel, AuditUserMixin):
    """Transport pricing rule by route, type, and date range."""

    __tablename__ = "transport_rates"

    transport_catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transport_catalog.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    rule_name: Mapped[str] = mapped_column(String(128), nullable=False)
    transport_type: Mapped[TransportType] = mapped_column(
        Enum(
            TransportType,
            name="transport_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    route_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    route_name: Mapped[str] = mapped_column(String(128), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    valid_to: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        server_default="SAR",
    )
    estimated_duration_minutes: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="1",
        index=True,
    )
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    transport_catalog: Mapped["TransportCatalog"] = relationship(back_populates="rates")

    __table_args__ = (
        CheckConstraint(
            "purchase_price >= 0",
            name="ck_transport_rates_price_non_negative",
        ),
        CheckConstraint(
            "valid_to >= valid_from",
            name="ck_transport_rates_valid_date_range",
        ),
        CheckConstraint(
            "estimated_duration_minutes IS NULL OR estimated_duration_minutes >= 0",
            name="ck_transport_rates_duration_non_negative",
        ),
        Index(
            "ix_transport_rates_tenant_catalog",
            "tenant_id",
            "transport_catalog_id",
        ),
        Index(
            "ix_transport_rates_tenant_transport_type",
            "tenant_id",
            "transport_type",
        ),
        Index(
            "ix_transport_rates_tenant_route_code",
            "tenant_id",
            "route_code",
        ),
        Index("ix_transport_rates_tenant_active", "tenant_id", "active"),
        Index(
            "ix_transport_rates_tenant_valid_range",
            "tenant_id",
            "valid_from",
            "valid_to",
        ),
    )


class ZiyaratCatalog(Base, BaseTenantModel, AuditUserMixin):
    """Master ziyarat service template — descriptive data only, no pricing."""

    __tablename__ = "ziyarat_catalog"

    service_name: Mapped[str] = mapped_column(String(128), nullable=False)
    city: Mapped[ZiyaratCity] = mapped_column(
        Enum(
            ZiyaratCity,
            name="ziyarat_city",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    vehicle_type: Mapped[ZiyaratVehicleType] = mapped_column(
        Enum(
            ZiyaratVehicleType,
            name="ziyarat_vehicle_type",
            values_callable=_enum_values,
            native_enum=True,
        ),
        nullable=False,
        index=True,
    )
    service_duration_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    covered_locations: Mapped[Optional[list[Any]]] = mapped_column(JSONB, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    rates: Mapped[list["ZiyaratRate"]] = relationship(
        back_populates="ziyarat_catalog",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "service_name",
            name="uq_ziyarat_catalog_tenant_service_name",
        ),
        Index("ix_ziyarat_catalog_tenant_city", "tenant_id", "city"),
        Index("ix_ziyarat_catalog_tenant_vehicle_type", "tenant_id", "vehicle_type"),
        Index("ix_ziyarat_catalog_tenant_active", "tenant_id", "active"),
    )


class ZiyaratRate(Base, BaseTenantModel, AuditUserMixin):
    """Ziyarat pricing rule — seasonal, promotional, and passenger-banded rates."""

    __tablename__ = "ziyarat_rates"

    ziyarat_catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ziyarat_catalog.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    rule_name: Mapped[str] = mapped_column(String(128), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    valid_to: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        server_default="SAR",
    )
    minimum_passengers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    maximum_passengers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="1",
        index=True,
    )
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    ziyarat_catalog: Mapped["ZiyaratCatalog"] = relationship(back_populates="rates")

    __table_args__ = (
        CheckConstraint(
            "purchase_price >= 0",
            name="ck_ziyarat_rates_price_non_negative",
        ),
        CheckConstraint(
            "valid_to >= valid_from",
            name="ck_ziyarat_rates_valid_date_range",
        ),
        CheckConstraint(
            "minimum_passengers IS NULL OR minimum_passengers >= 1",
            name="ck_ziyarat_rates_min_passengers",
        ),
        CheckConstraint(
            "maximum_passengers IS NULL OR minimum_passengers IS NULL "
            "OR maximum_passengers >= minimum_passengers",
            name="ck_ziyarat_rates_passenger_range",
        ),
        Index(
            "ix_ziyarat_rates_tenant_catalog",
            "tenant_id",
            "ziyarat_catalog_id",
        ),
        Index("ix_ziyarat_rates_tenant_active", "tenant_id", "active"),
        Index(
            "ix_ziyarat_rates_tenant_valid_range",
            "tenant_id",
            "valid_from",
            "valid_to",
        ),
        Index("ix_ziyarat_rates_tenant_priority", "tenant_id", "priority"),
    )


class UmrahPackageCategory(str, PyEnum):
    STAR_5 = "5_star"
    STAR_4 = "4_star"
    STAR_3 = "3_star"
    STAR_2 = "2_star"
    ECONOMY = "economy"
    SHARING = "sharing"


class UmrahPackageFlightClass(str, PyEnum):
    ECONOMY = "economy"
    BUSINESS = "business"
    FIRST_CLASS = "first_class"


class UmrahPackageTransportType(str, PyEnum):
    PRIVATE = "private"
    SHARING = "sharing"
    MINISTRY = "ministry"


class UmrahPackage(Base, BaseTenantModel, AuditUserMixin):
    """Ready-made Umrah package with manually entered snapshot details."""

    __tablename__ = "umrah_packages"

    package_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    package_category: Mapped[UmrahPackageCategory] = mapped_column(
        Enum(
            UmrahPackageCategory,
            name="package_calculation_package_category",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=False,
        index=True,
    )
    total_days: Mapped[int] = mapped_column(Integer, nullable=False)
    days_makkah: Mapped[int] = mapped_column(Integer, nullable=False)
    days_madinah: Mapped[int] = mapped_column(Integer, nullable=False)
    passenger_limit: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="20",
    )
    valid_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    valid_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    travel_from_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    travel_to_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        server_default="SAR",
    )
    price_double: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    price_triple: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    price_quad: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    price_quint: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    price_sharing: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    makkah_hotel_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    makkah_distance_from_haram: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    makkah_meal_plan: Mapped[Optional[HotelMealPlan]] = mapped_column(
        Enum(
            HotelMealPlan,
            name="hotel_meal_plan",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    makkah_check_in: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    makkah_check_out: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    makkah_hotel_star: Mapped[Optional[HotelStarRating]] = mapped_column(
        Enum(
            HotelStarRating,
            name="hotel_star_rating",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    makkah_has_shuttle: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    madinah_hotel_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    madinah_distance_from_nabwi: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    madinah_meal_plan: Mapped[Optional[HotelMealPlan]] = mapped_column(
        Enum(
            HotelMealPlan,
            name="hotel_meal_plan",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    madinah_check_in: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    madinah_check_out: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    madinah_hotel_star: Mapped[Optional[HotelStarRating]] = mapped_column(
        Enum(
            HotelStarRating,
            name="hotel_star_rating",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    madinah_has_shuttle: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    flight_carrier: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    departure_city: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    flight_class: Mapped[Optional[UmrahPackageFlightClass]] = mapped_column(
        Enum(
            UmrahPackageFlightClass,
            name="umrah_package_flight_class",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    baggage_allowance_kg: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    visa_included: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    transport_included: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    transport_type: Mapped[Optional[UmrahPackageTransportType]] = mapped_column(
        Enum(
            UmrahPackageTransportType,
            name="package_calculation_transport_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    transport_vehicle_type: Mapped[Optional[ZiyaratVehicleType]] = mapped_column(
        Enum(
            ZiyaratVehicleType,
            name="ziyarat_vehicle_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    transport_route_codes: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="[]",
    )
    ziyarat_included: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    ziyarat_makkah: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    ziyarat_madinah: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    ziyarat_vehicle_type: Mapped[Optional[ZiyaratVehicleType]] = mapped_column(
        Enum(
            ZiyaratVehicleType,
            name="ziyarat_vehicle_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    ziyarat_makkah_vehicle_type: Mapped[Optional[ZiyaratVehicleType]] = mapped_column(
        Enum(
            ZiyaratVehicleType,
            name="ziyarat_vehicle_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    ziyarat_madinah_vehicle_type: Mapped[Optional[ZiyaratVehicleType]] = mapped_column(
        Enum(
            ZiyaratVehicleType,
            name="ziyarat_vehicle_type",
            values_callable=_enum_values,
            native_enum=True,
            create_type=False,
        ),
        nullable=True,
    )
    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
        index=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "package_name",
            name="uq_umrah_packages_tenant_name",
        ),
        CheckConstraint("total_days >= 0", name="ck_umrah_packages_total_days"),
        CheckConstraint("days_makkah >= 0", name="ck_umrah_packages_days_makkah"),
        CheckConstraint("days_madinah >= 0", name="ck_umrah_packages_days_madinah"),
        CheckConstraint(
            "passenger_limit >= 1",
            name="ck_umrah_packages_passenger_limit",
        ),
        CheckConstraint("price_double >= 0", name="ck_umrah_packages_price_double"),
        CheckConstraint("price_triple >= 0", name="ck_umrah_packages_price_triple"),
        CheckConstraint("price_quad >= 0", name="ck_umrah_packages_price_quad"),
        CheckConstraint("price_quint >= 0", name="ck_umrah_packages_price_quint"),
        CheckConstraint("price_sharing >= 0", name="ck_umrah_packages_price_sharing"),
        CheckConstraint(
            "makkah_distance_from_haram IS NULL OR makkah_distance_from_haram >= 0",
            name="ck_umrah_packages_makkah_distance",
        ),
        CheckConstraint(
            "madinah_distance_from_nabwi IS NULL OR madinah_distance_from_nabwi >= 0",
            name="ck_umrah_packages_madinah_distance",
        ),
        CheckConstraint(
            "baggage_allowance_kg IS NULL OR baggage_allowance_kg >= 0",
            name="ck_umrah_packages_baggage",
        ),
        CheckConstraint(
            "valid_from IS NULL OR valid_to IS NULL OR valid_to >= valid_from",
            name="ck_umrah_packages_valid_date_range",
        ),
        CheckConstraint(
            "travel_from_date IS NULL OR travel_to_date IS NULL "
            "OR travel_to_date >= travel_from_date",
            name="ck_umrah_packages_travel_date_range",
        ),
        CheckConstraint(
            "makkah_check_in IS NULL OR makkah_check_out IS NULL "
            "OR makkah_check_out >= makkah_check_in",
            name="ck_umrah_packages_makkah_hotel_dates",
        ),
        CheckConstraint(
            "madinah_check_in IS NULL OR madinah_check_out IS NULL "
            "OR madinah_check_out >= madinah_check_in",
            name="ck_umrah_packages_madinah_hotel_dates",
        ),
        Index("ix_umrah_packages_tenant_active", "tenant_id", "active"),
        Index("ix_umrah_packages_tenant_category", "tenant_id", "package_category"),
    )
