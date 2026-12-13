"""Legacy constants retained for historical Alembic migrations only."""

from __future__ import annotations

from enum import Enum

HEALTHCARE_TENANT_INDUSTRY_LABEL = "Healthcare"
HEALTHCARE_INDUSTRY_KEY = "healthcare"

TABLE_DOCTOR_PROFILES = "doctor_profiles"
TABLE_DOCTOR_SERVICES = "doctor_services"
TABLE_AVAILABILITY_RULES = "availability_rules"
TABLE_AVAILABILITY_EXCEPTIONS = "availability_exceptions"
TABLE_APPOINTMENTS = "appointments"
TABLE_APPOINTMENT_STATUS_EVENTS = "appointment_status_events"

PG_ENUM_APPOINTMENT_STATUS = "appointmentstatus"
PG_ENUM_AVAILABILITY_EXCEPTION_KIND = "availabilityexceptionkind"


class AppointmentStatus(str, Enum):
    REQUESTED = "requested"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class AvailabilityExceptionKind(str, Enum):
    BLOCK = "block"
    EXTRA = "extra"
