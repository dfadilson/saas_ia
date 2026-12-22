from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


# Passwords of staff accounts created or reset by an administrator (the portal generates 20 characters).
MIN_PASSWORD_LENGTH = 12


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TenantSettingsUpdate(StrictModel):
    ai_auto_resume_minutes: int | None = None
    appointment_buffer_minutes: int | None = Field(default=None, ge=0, le=120)
    last_booking_lead_minutes: int | None = None
    # Leva e traz prices in cents; null clears the price (no charge).
    pickup_price_cents: int | None = Field(default=None, ge=0, le=100000000)
    delivery_price_cents: int | None = Field(default=None, ge=0, le=100000000)
    pickup_delivery_price_cents: int | None = Field(default=None, ge=0, le=100000000)
    # true = pets of the same order are picked up and delivered together in one trip.
    pickup_group_together: bool | None = None

    @model_validator(mode="after")
    def validate_settings(self) -> "TenantSettingsUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one setting must be provided")
        if self.ai_auto_resume_minutes not in (None, 10, 30, 1440):
            raise ValueError("ai_auto_resume_minutes must be 10, 30, 1440 or null")
        if "pickup_group_together" in self.model_fields_set and self.pickup_group_together is None:
            raise ValueError("pickup_group_together cannot be null")
        if "appointment_buffer_minutes" in self.model_fields_set and self.appointment_buffer_minutes is None:
            raise ValueError("appointment_buffer_minutes cannot be null")
        if "last_booking_lead_minutes" in self.model_fields_set and self.last_booking_lead_minutes not in (0, 15, 30, 60, 120):
            raise ValueError("last_booking_lead_minutes must be 0, 15, 30, 60 or 120")
        return self


class ServiceCreate(StrictModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    duration_minutes: int = Field(gt=0, le=1440)
    price_cents: int = Field(ge=0, le=2147483647)
    is_active: bool = True


class ServiceStatusUpdate(StrictModel):
    is_active: bool


class ServiceUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    duration_minutes: int | None = Field(default=None, gt=0, le=1440)
    price_cents: int | None = Field(default=None, ge=0, le=2147483647)

    @model_validator(mode="after")
    def require_change(self) -> "ServiceUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one service field must be provided")
        return self


class ServiceVariantCreate(StrictModel):
    pet_size: str = Field(pattern=r"^(SMALL|MEDIUM|LARGE|GIANT|ALL)$")
    price: Decimal = Field(ge=0, le=Decimal("99999999.99"))
    duration_minutes: int = Field(gt=0, le=1440)
    is_active: bool = True


class ServiceVariantUpdate(StrictModel):
    price: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"))
    duration_minutes: int | None = Field(default=None, gt=0, le=1440)
    is_active: bool | None = None


class VariantStatusUpdate(StrictModel):
    is_active: bool


class ServiceVariantRead(BaseModel):
    id: UUID
    tenant_id: UUID
    service_id: UUID
    pet_size: str
    price: Decimal
    duration_minutes: int
    is_active: bool


class ServiceStatusRead(BaseModel):
    id: UUID
    tenant_id: UUID
    is_active: bool


class ServiceVariantStatusRead(BaseModel):
    id: UUID
    tenant_id: UUID
    service_id: UUID
    is_active: bool


class BreedRead(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    species: str
    default_size: str
    coat_type: str
    notes: str | None = None
    is_active: bool


class BreedCreate(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    species: str = Field(default="DOG", pattern=r"^(DOG|CAT|OTHER)$")
    default_size: str = Field(pattern=r"^(SMALL|MEDIUM|LARGE|GIANT)$")
    coat_type: str = Field(default="SHORT", pattern=r"^(SHORT|MEDIUM|LONG|DOUBLE_COAT)$")
    notes: str | None = Field(default=None, max_length=2000)


class BreedUpdate(StrictModel):
    default_size: str | None = Field(default=None, pattern=r"^(SMALL|MEDIUM|LARGE|GIANT)$")
    coat_type: str | None = Field(default=None, pattern=r"^(SHORT|MEDIUM|LONG|DOUBLE_COAT)$")
    notes: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class BreedRuleUpsert(StrictModel):
    service_id: UUID
    custom_duration_minutes: int | None = Field(default=None, gt=0, le=1440)
    custom_price: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"))
    notes_for_ai: str | None = Field(default=None, max_length=2000)
    is_applicable: bool = True

    @model_validator(mode="after")
    def require_override(self) -> "BreedRuleUpsert":
        if self.is_applicable and self.custom_duration_minutes is None and self.custom_price is None and self.notes_for_ai is None:
            raise ValueError("At least one rule field is required")
        return self


class PetUpdate(StrictModel):
    size: str | None = Field(default=None, pattern=r"^(SMALL|MEDIUM|LARGE|GIANT)$")
    breed_id: UUID | None = None


class ServiceQuoteRequest(StrictModel):
    service_id: UUID
    pet_id: UUID | None = None
    breed_id: UUID | None = None
    pet_size: str | None = Field(default=None, pattern=r"^(SMALL|MEDIUM|LARGE|GIANT)$")


class ServiceQuoteRead(BaseModel):
    available: bool
    reason: str | None = None
    service_id: UUID
    price: Decimal | None = None
    duration_minutes: int | None = None
    pet_size: str | None = None
    source: str | None = None
    notes_for_ai: str | None = None


class ServiceRead(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    description: str | None = None
    duration_minutes: int
    price_cents: int
    is_active: bool
    variants: list[ServiceVariantRead] = Field(default_factory=list)


class CustomerCreate(StrictModel):
    full_name: str = Field(min_length=1, max_length=200)
    phone_e164: str = Field(pattern=r"^\+[1-9]\d{7,14}$")
    lgpd_consent_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=4000)
    address_line: str | None = Field(default=None, min_length=5, max_length=500)


class CustomerAddressUpdate(StrictModel):
    address_line: str | None = Field(default=None, min_length=5, max_length=500)


class CustomerRead(BaseModel):
    id: UUID
    tenant_id: UUID
    full_name: str
    phone_e164: str
    lgpd_consent_at: datetime | None = None
    notes: str | None = None
    address_line: str | None = None


class PetCreate(StrictModel):
    customer_id: UUID
    name: str = Field(min_length=1, max_length=120)
    species: str = Field(min_length=1, max_length=80)
    breed: str | None = Field(default=None, max_length=120)
    size: str | None = Field(default=None, pattern=r"^(SMALL|MEDIUM|LARGE|GIANT)$")
    breed_id: UUID | None = None
    medical_or_behavior_notes: str | None = Field(default=None, max_length=4000)


class PetRead(BaseModel):
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    name: str
    species: str
    breed: str | None = None
    size: str | None = None
    breed_id: UUID | None = None
    medical_or_behavior_notes: str | None = None


class AppointmentCreate(StrictModel):
    customer_id: UUID
    pet_id: UUID | None = None
    service_id: UUID
    professional_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime | None = None
    requires_pickup: bool = False
    notes: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_time_range(self) -> "AppointmentCreate":
        if self.starts_at.tzinfo is None or (self.ends_at is not None and self.ends_at.tzinfo is None):
            raise ValueError("Appointment timestamps must include a timezone")
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self


class AppointmentRead(BaseModel):
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    pet_id: UUID | None = None
    service_id: UUID
    professional_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime
    status: str
    requires_pickup: bool
    notes: str | None = None


class TenantMembershipRead(BaseModel):
    tenant_id: UUID
    tenant_name: str
    timezone: str
    role: str
    vertical_type: str
    enabled_modules: dict[str, StrictBool]
    via_platform: bool = False


class MeRead(BaseModel):
    user_id: UUID
    platform_roles: list[str]
    tenant_memberships: list[TenantMembershipRead]


class PlatformTenantStatusUpdate(StrictModel):
    is_active: bool


class PlatformTenantCreate(StrictModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
    vertical_type: Literal["PETSHOP", "BARBEARIA"]
    enabled_modules: dict[str, StrictBool]
    owner_username: str = Field(pattern=r"^[a-z0-9._-]{3,40}$")
    owner_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=72)


class TenantMemberCreate(StrictModel):
    username: str = Field(pattern=r"^[a-z0-9._-]{3,40}$")
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=72)
    display_name: str = Field(min_length=1, max_length=160)
    role: Literal["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"]


class MemberPasswordReset(StrictModel):
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=72)


class PublicLeadCreate(StrictModel):
    contact_name: str = Field(min_length=2, max_length=120)
    business_name: str = Field(min_length=2, max_length=120)
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    phone: str = Field(min_length=8, max_length=30)
    city_state: str = Field(min_length=2, max_length=100)
    establishment_type: Literal["PETSHOP", "BARBERSHOP", "SALON", "CLINIC", "OTHER"]
    employee_count: Literal["1", "2-5", "6-15", "16+"]
    interests: list[Literal["WHATSAPP_AI", "SCHEDULING_TEAM", "PICKUP_DELIVERY"]] = Field(default_factory=list, max_length=3)
    notes: str | None = Field(default=None, max_length=1000)
    website: str = Field(default="", max_length=300)


class SiteVisitCreate(StrictModel):
    """Anonymous page-view beacon from the public sites. No personal data is accepted."""

    site: Literal["zuxoia", "cliente"]
    utm_source: str | None = Field(default=None, max_length=60)
    utm_campaign: str | None = Field(default=None, max_length=60)
    referrer_host: str | None = Field(default=None, max_length=253)
    is_new_visitor: bool = False


class TenantMemberUpdate(StrictModel):
    role: Literal["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"] | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> "TenantMemberUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one membership field must be provided")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Membership changes cannot be null")
        return self


class PlatformLeadStatusUpdate(StrictModel):
    status: Literal["NEW", "CONTACTED", "QUALIFIED", "DISMISSED"]


class TenantModulesUpdate(StrictModel):
    enabled_modules: dict[str, StrictBool]


class ProfessionalCreate(StrictModel):
    display_name: str = Field(min_length=1, max_length=160)
    user_id: UUID | None = None
    is_active: bool = True


class BusinessHoursDay(StrictModel):
    weekday: int = Field(ge=0, le=6)
    opens_at: time | None = None
    closes_at: time | None = None
    is_closed: bool = False

    @model_validator(mode="after")
    def validate_hours(self) -> "BusinessHoursDay":
        if self.is_closed and (self.opens_at is not None or self.closes_at is not None):
            raise ValueError("Closed days must not have opening times")
        if not self.is_closed and (
            self.opens_at is None or self.closes_at is None or self.closes_at <= self.opens_at
        ):
            raise ValueError("Open days require a valid time range")
        return self


class BusinessHoursReplace(StrictModel):
    days: list[BusinessHoursDay] = Field(min_length=7, max_length=7)

    @model_validator(mode="after")
    def validate_unique_weekdays(self) -> "BusinessHoursReplace":
        if {day.weekday for day in self.days} != set(range(7)):
            raise ValueError("Provide exactly one record for each weekday")
        return self


class AvailabilityRead(BaseModel):
    professional_id: UUID | None
    starts_at: datetime
    ends_at: datetime


class PickupDeliveryCreate(StrictModel):
    address_line: str = Field(min_length=5, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)
    # BOTH = busca e entrega; PICKUP_ONLY = só busca; DELIVERY_ONLY = só entrega.
    leg: Literal["BOTH", "PICKUP_ONLY", "DELIVERY_ONLY"] = "BOTH"


class AppointmentOperationalCreate(AppointmentCreate):
    pickup: PickupDeliveryCreate | None = None


class AppointmentStatusUpdate(StrictModel):
    status: str


class AppointmentUpdate(StrictModel):
    """Reschedule (new start, same duration) and/or edit the observations of an appointment."""
    starts_at: datetime | None = None
    professional_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_update(self) -> "AppointmentUpdate":
        if not self.model_fields_set:
            raise ValueError("No change supplied")
        if self.starts_at is not None and self.starts_at.tzinfo is None:
            raise ValueError("starts_at must include a timezone")
        return self


class PickupUpdate(StrictModel):
    status: str | None = None
    driver_user_id: UUID | None = None
    address_line: str | None = Field(default=None, min_length=5, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)


class SupportTicketCreate(StrictModel):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=3, max_length=4000)


class SupportTicketStatusUpdate(StrictModel):
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED"]


class KnowledgeEntryCreate(StrictModel):
    category: str = Field(min_length=1, max_length=80)
    question_or_topic: str = Field(min_length=1, max_length=500)
    answer_or_rule: str = Field(min_length=1, max_length=8000)


class KnowledgeApproval(StrictModel):
    status: str = "APPROVED"
