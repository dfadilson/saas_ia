from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.core.database import execute_query
from app.api.v1.endpoints.appointments import _scope_professional_query
from app.api.v1.endpoints.pickup_knowledge import _scope_pickup_query
from app.security.auth import TenantContext, require_roles
from app.services.scheduling import compute_capacity_slot_ranges, compute_slot_ranges, postgres_weekday
from app.main import app
from test_api_security import FakeRPC, FakeSupabase, TENANT_A, USER_A, make_user, override_auth


def test_availability_slots_are_deterministic_and_skip_occupied_ranges() -> None:
    opening = datetime(2035, 5, 7, 9, 0, tzinfo=UTC)
    closing = datetime(2035, 5, 7, 12, 0, tzinfo=UTC)
    occupied = [(datetime(2035, 5, 7, 10, 0, tzinfo=UTC), datetime(2035, 5, 7, 11, 0, tzinfo=UTC))]
    slots = compute_slot_ranges(opening, closing, timedelta(minutes=60), occupied)
    assert [(start.hour, start.minute) for start, _ in slots] == [(9, 0), (11, 0)]
    assert all(end - start == timedelta(minutes=60) for start, end in slots)


def test_unassigned_availability_obeys_tenant_concurrent_capacity() -> None:
    opening = datetime(2035, 5, 7, 9, 0, tzinfo=UTC)
    closing = datetime(2035, 5, 7, 10, 0, tzinfo=UTC)
    busy = [(opening, closing)]
    assert compute_capacity_slot_ranges(opening, closing, timedelta(minutes=60), busy, 1) == []
    assert compute_capacity_slot_ranges(opening, closing, timedelta(minutes=60), busy, 2) == [(opening, closing)]


def test_business_hours_use_postgres_sunday_zero_weekday_convention() -> None:
    from datetime import date

    # 2024-05-22 is Wednesday: Python weekday() is 2, PostgreSQL DOW is 3.
    assert date(2024, 5, 22).weekday() == 2
    assert postgres_weekday(date(2024, 5, 22)) == 3
    assert postgres_weekday(date(2024, 5, 19)) == 0


def test_conflicting_database_insert_maps_to_http_409() -> None:
    class Conflict(Exception):
        code = "23P01"

    class Query:
        def execute(self) -> None:
            raise Conflict()

    with pytest.raises(HTTPException) as error:
        execute_query(Query(), operation="create_appointment")
    assert error.value.status_code == 409


def test_roles_are_denied_by_default_for_unlisted_roles() -> None:
    context = TenantContext(
        tenant_id=UUID("a1000000-0000-4000-8000-000000000001"),
        name="Synthetic tenant",
        vertical_type="PETSHOP",
        enabled_modules={"pets": True},
        role="DRIVER",
    )
    dependency = require_roles({"TENANT_ADMIN", "MANAGER"})
    with pytest.raises(HTTPException) as error:
        dependency(context=context)
    assert error.value.status_code == 403


def test_receptionist_cannot_approve_knowledge_base_entries() -> None:
    context = TenantContext(
        tenant_id=UUID("a1000000-0000-4000-8000-000000000001"),
        name="Synthetic tenant",
        vertical_type="PETSHOP",
        enabled_modules={"pets": True},
        role="RECEPTIONIST",
    )
    dependency = require_roles({"TENANT_ADMIN", "MANAGER"})
    with pytest.raises(HTTPException) as error:
        dependency(context=context)
    assert error.value.status_code == 403


def test_driver_and_professional_queries_are_limited_to_assigned_records() -> None:
    class Query:
        def __init__(self) -> None:
            self.filters: list[tuple[str, object]] = []

        def eq(self, column: str, value: object) -> "Query":
            self.filters.append((column, value))
            return self

        def in_(self, column: str, values: list[str]) -> "Query":
            self.filters.append((column, values))
            return self

    user_id = UUID("a0000000-0000-4000-8000-000000000001")
    pickup_query = _scope_pickup_query(Query(), "DRIVER", user_id)
    appointment_query = _scope_professional_query(Query(), "PROFESSIONAL", ["professional-1"])
    assert pickup_query.filters == [("driver_user_id", str(user_id))]
    assert appointment_query.filters == [("professional_id", ["professional-1"])]


@pytest_asyncio.fixture
async def operational_client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_knowledge_draft_and_approval_role_and_mfa(operational_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    audit_calls: list[dict[str, object]] = []

    async def record_audit(**kwargs: object) -> None:
        audit_calls.append(kwargs)

    monkeypatch.setattr("app.api.v1.endpoints.pickup_knowledge.record_audit_log", record_audit)
    fake = FakeSupabase(role="MANAGER")
    override_auth(fake, user=make_user(aal="aal1"))
    root = f"/api/v1/tenants/{TENANT_A}/knowledge-base"
    created = await operational_client.post(root, json={
        "category": "servicos", "question_or_topic": "Banho", "answer_or_rule": "Consulte a equipe"
    })
    created_admin_draft = await operational_client.post(root, json={
        "category": "horarios", "question_or_topic": "Funcionamento", "answer_or_rule": "Consulte a agenda"
    })
    assert created.status_code == 201
    entry_id = created.json()["id"]
    assert created.json()["status"] == "DRAFT"
    admin_entry_id = created_admin_draft.json()["id"]

    fake.rows["tenant_memberships"][0]["role"] = "TENANT_ADMIN"
    override_auth(fake, user=make_user(aal="aal1"))
    denied = await operational_client.post(f"{root}/{entry_id}/approve", json={})
    assert denied.status_code == 403
    assert fake.rows["knowledge_base_entries"][0]["status"] == "DRAFT"

    fake.rows["tenant_memberships"][0]["role"] = "MANAGER"
    override_auth(fake, user=make_user(aal="aal1"))
    manager_approved = await operational_client.post(f"{root}/{entry_id}/approve", json={})
    assert manager_approved.status_code == 200
    assert manager_approved.json()["status"] == "APPROVED"

    fake.rows["tenant_memberships"][0]["role"] = "TENANT_ADMIN"
    override_auth(fake, user=make_user(aal="aal2"))
    approved = await operational_client.post(f"{root}/{admin_entry_id}/approve", json={})
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["approved_by"] == str(USER_A)
    assert [call["action"] for call in audit_calls] == ["knowledge.create", "knowledge.create", "knowledge.approve", "knowledge.approve"]


@pytest.mark.asyncio
async def test_receptionist_cannot_create_or_approve_knowledge(operational_client: AsyncClient) -> None:
    fake = FakeSupabase(role="RECEPTIONIST")
    override_auth(fake)
    root = f"/api/v1/tenants/{TENANT_A}/knowledge-base"
    body = {"category": "geral", "question_or_topic": "Horário", "answer_or_rule": "Consulte a loja"}
    created = await operational_client.post(root, json=body)
    assert created.status_code == 403
    denied_approval = await operational_client.post(f"{root}/{uuid4()}/approve", json={})
    assert denied_approval.status_code == 403
    assert not fake.rows["knowledge_base_entries"]


@pytest.mark.asyncio
async def test_appointment_pickup_is_linked_and_audited(operational_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import scheduling
    from app.services.quote_service import ServiceQuote

    audit_calls: list[dict[str, object]] = []

    async def record_audit(**kwargs: object) -> None:
        audit_calls.append(kwargs)

    def slots(*_: object, **__: object) -> list[dict[str, object]]:
        return [{"professional_id": None, "starts_at": "2035-05-07T13:00:00+00:00", "ends_at": "2035-05-07T14:00:00+00:00"}]

    monkeypatch.setattr(scheduling, "available_slots", slots)
    monkeypatch.setattr("app.services.quote_service.quote_service", lambda *_args, **_kwargs: ServiceQuote(True, UUID("a5000000-0000-4000-8000-000000000001"), duration_minutes=60, pet_size="MEDIUM", source="BASE_SERVICE"))
    monkeypatch.setattr("app.api.v1.endpoints.appointments.record_audit_log", record_audit)
    fake = FakeSupabase(role="MANAGER")
    monkeypatch.setattr(fake, "rpc", lambda name, arguments: FakeRPC(fake, name, arguments), raising=False)
    override_auth(fake, user=make_user(aal="aal1"))
    response = await operational_client.post(
        f"/api/v1/tenants/{TENANT_A}/appointments",
        json={
            "customer_id": "a3000000-0000-4000-8000-000000000001",
            "pet_id": "a4000000-0000-4000-8000-000000000001",
            "service_id": "a5000000-0000-4000-8000-000000000001",
            "starts_at": "2035-05-07T10:00:00-03:00",
            "requires_pickup": True,
            "pickup": {"address_line": "Rua Sintética, 123", "notes": "Portão azul"},
        },
    )
    assert response.status_code == 201
    appointment = response.json()
    assert appointment["professional_id"] is None
    assert datetime.fromisoformat(appointment["ends_at"]) == datetime.fromisoformat("2035-05-07T11:00:00-03:00")
    assert len(fake.rows["pickup_deliveries"]) == 1
    delivery = fake.rows["pickup_deliveries"][0]
    assert delivery["appointment_id"] == appointment["id"]
    assert delivery["address_line"] == "Rua Sintética, 123"
    assert audit_calls[0]["action"] == "appointment.create"
    assert audit_calls[0]["resource_id"] == UUID(appointment["id"])


@pytest.mark.asyncio
async def test_manager_deletes_only_own_tenant_appointment_and_roles_are_limited(operational_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    audit_calls: list[dict[str, object]] = []

    async def record_audit(**kwargs: object) -> None:
        audit_calls.append(kwargs)

    monkeypatch.setattr("app.api.v1.endpoints.appointments.record_audit_log", record_audit)
    mine, other = "a7000000-0000-4000-8000-0000000000a1", "a7000000-0000-4000-8000-0000000000b2"
    fake = FakeSupabase(role="MANAGER")
    fake.rows["appointments"] = [
        {"id": mine, "tenant_id": str(TENANT_A), "requires_pickup": False},
        {"id": other, "tenant_id": str(uuid4()), "requires_pickup": False},
    ]
    override_auth(fake, user=make_user(aal="aal1"))
    root = f"/api/v1/tenants/{TENANT_A}/appointments"
    assert (await operational_client.delete(f"{root}/{other}")).status_code == 404
    assert (await operational_client.delete(f"{root}/{mine}")).status_code == 204
    assert [row["id"] for row in fake.rows["appointments"]] == [other]
    assert audit_calls[0]["action"] == "appointment.delete"
    receptionist = FakeSupabase(role="RECEPTIONIST")
    receptionist.rows["appointments"] = [{"id": mine, "tenant_id": str(TENANT_A), "requires_pickup": False}]
    override_auth(receptionist, user=make_user(aal="aal1"))
    assert (await operational_client.delete(f"{root}/{mine}")).status_code == 403
    assert receptionist.rows["appointments"]


@pytest.mark.asyncio
async def test_driver_can_only_list_and_update_own_delivery(operational_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def record_audit(**_: object) -> None:
        return None

    monkeypatch.setattr("app.api.v1.endpoints.pickup_knowledge.record_audit_log", record_audit)
    own_delivery = "a8000000-0000-4000-8000-000000000001"
    other_delivery = "b8000000-0000-4000-8000-000000000001"
    other_driver = "b0000000-0000-4000-8000-000000000002"
    fake = FakeSupabase(role="DRIVER")
    fake.rows["pickup_deliveries"] = [
        {"id": own_delivery, "tenant_id": str(TENANT_A), "appointment_id": "a7000000-0000-4000-8000-000000000001", "driver_user_id": str(USER_A), "address_line": "Endereço A", "status": "SCHEDULED", "notes": None},
        {"id": other_delivery, "tenant_id": str(TENANT_A), "appointment_id": "a7000000-0000-4000-8000-000000000002", "driver_user_id": other_driver, "address_line": "Endereço B", "status": "SCHEDULED", "notes": None},
    ]
    override_auth(fake)
    root = f"/api/v1/tenants/{TENANT_A}/pickup-deliveries"
    listed = await operational_client.get(root)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [own_delivery]

    updated = await operational_client.patch(f"{root}/{own_delivery}", json={"status": "EN_ROUTE_PICKUP"})
    assert updated.status_code == 200
    denied_other = await operational_client.patch(f"{root}/{other_delivery}", json={"status": "EN_ROUTE_PICKUP"})
    assert denied_other.status_code == 403
    denied_reassignment = await operational_client.patch(f"{root}/{own_delivery}", json={"driver_user_id": other_driver})
    assert denied_reassignment.status_code == 403


@pytest.mark.asyncio
async def test_professional_sees_only_own_appointments(operational_client: AsyncClient) -> None:
    own_professional = "a6000000-0000-4000-8000-000000000001"
    other_professional = "b6000000-0000-4000-8000-000000000001"
    fake = FakeSupabase(role="PROFESSIONAL")
    fake.rows["professionals"] = [
        {"id": own_professional, "tenant_id": str(TENANT_A), "user_id": str(USER_A), "display_name": "Profissional A", "is_active": True},
        {"id": other_professional, "tenant_id": str(TENANT_A), "user_id": "b0000000-0000-4000-8000-000000000001", "display_name": "Profissional B", "is_active": True},
    ]
    fake.rows["appointments"] = [
        {"id": "a7000000-0000-4000-8000-000000000001", "tenant_id": str(TENANT_A), "professional_id": own_professional, "starts_at": "2035-05-07T13:00:00+00:00"},
        {"id": "b7000000-0000-4000-8000-000000000001", "tenant_id": str(TENANT_A), "professional_id": other_professional, "starts_at": "2035-05-07T14:00:00+00:00"},
    ]
    override_auth(fake)
    response = await operational_client.get(f"/api/v1/tenants/{TENANT_A}/appointments")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == ["a7000000-0000-4000-8000-000000000001"]


@pytest.mark.asyncio
async def test_breed_service_rules_list_and_delete_are_tenant_scoped(
    operational_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def record_audit(**_: object) -> None:
        return None

    monkeypatch.setattr("app.api.v1.endpoints.catalog.record_audit_log", record_audit)
    breed_id = "a4000000-0000-4000-8000-000000000001"
    service_id = "a5000000-0000-4000-8000-000000000001"
    own_rule_id = "ab000000-0000-4000-8000-000000000001"
    foreign_rule_id = "bb000000-0000-4000-8000-000000000001"
    fake = FakeSupabase(role="MANAGER")
    fake.rows["breed_service_rules"] = [
        {
            "id": own_rule_id, "tenant_id": str(TENANT_A), "breed_id": breed_id,
            "service_id": service_id, "custom_duration_minutes": 90,
            "custom_price": "75.00", "notes_for_ai": "Pelagem longa",
        },
        {
            "id": foreign_rule_id, "tenant_id": "b1000000-0000-4000-8000-000000000001",
            "breed_id": "b4000000-0000-4000-8000-000000000001",
            "service_id": "b5000000-0000-4000-8000-000000000001",
            "custom_duration_minutes": None, "custom_price": "80.00", "notes_for_ai": None,
        },
    ]
    override_auth(fake, user=make_user(aal="aal1"))

    listed = await operational_client.get(
        f"/api/v1/tenants/{TENANT_A}/breeds/service-rules?service_id={service_id}"
    )
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [own_rule_id]

    removed = await operational_client.delete(
        f"/api/v1/tenants/{TENANT_A}/breeds/{breed_id}/service-rules/{service_id}"
    )
    assert removed.status_code == 204
    assert all(row["id"] != own_rule_id for row in fake.rows["breed_service_rules"])
    assert any(row["id"] == foreign_rule_id for row in fake.rows["breed_service_rules"])

    missing = await operational_client.delete(
        f"/api/v1/tenants/{TENANT_A}/breeds/{breed_id}/service-rules/{service_id}"
    )
    assert missing.status_code == 404
