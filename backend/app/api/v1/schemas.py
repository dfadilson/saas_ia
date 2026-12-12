from datetime import date, datetime, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServiceCreate(StrictModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    duration_minutes: int = Field(gt=0, le=1440)
    price_cents: int = Field(ge=0, le=2147483647)
    is_active: bool = True


class ServiceRead(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    description: str | None = None
    duration_minutes: int
    price_cents: int
    is_active: bool


class CustomerCreate(StrictModel):
    full_name: str = Field(min_length=1, max_length=200)
    phone_e164: str = Field(pattern=r"^\+[1-9]\d{7,14}$")
    lgpd_consent_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=4000)


class CustomerRead(BaseModel):
    id: UUID
    tenant_id: UUID
    full_name: str
    phone_e164: str
    lgpd_consent_at: datetime | None = None
    notes: str | None = None


class PetCreate(StrictModel):
    customer_id: UUID
    name: str = Field(min_length=1, max_length=120)
    species: str = Field(min_length=1, max_length=80)
    breed: str | None = Field(default=None, max_length=120)
    size: str | None = Field(default=None, max_length=40)
    medical_or_behavior_notes: str | None = Field(default=None, max_length=4000)


class PetRead(BaseModel):
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    name: str
    species: str
    breed: str | None = None
    size: str | None = None
    medical_or_behavior_notes: str | None = None


class AppointmentCreate(StrictModel):
    customer_id: UUID
    pet_id: UUID | None = None
    service_id: UUID
    professional_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime
    requires_pickup: bool = False
    notes: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_time_range(self) -> "AppointmentCreate":
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("Appointment timestamps must include a timezone")
        if self.ends_at <= self.starts_at:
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


class TenantMembershipRead(BaseModel):
    tenant_id: UUID
    tenant_name: str
    role: str
    vertical_type: str
    enabled_modules: dict[str, StrictBool]


class MeRead(BaseModel):
    user_id: UUID
    platform_roles: list[str]
    tenant_memberships: list[TenantMembershipRead]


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


class AppointmentOperationalCreate(AppointmentCreate):
    pickup: PickupDeliveryCreate | None = None


class AppointmentStatusUpdate(StrictModel):
    status: str


class PickupUpdate(StrictModel):
    status: str | None = None
    driver_user_id: UUID | None = None


class KnowledgeEntryCreate(StrictModel):
    category: str = Field(min_length=1, max_length=80)
    question_or_topic: str = Field(min_length=1, max_length=500)
    answer_or_rule: str = Field(min_length=1, max_length=8000)


class KnowledgeApproval(StrictModel):
    status: str = "APPROVED"
