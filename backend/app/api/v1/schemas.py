from datetime import datetime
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
