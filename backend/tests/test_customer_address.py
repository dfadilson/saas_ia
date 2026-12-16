from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.integrations.whatsapp.agent import WhatsAppAgent, _remember_address, process_customer_message
from app.main import app
from test_api_security import TENANT_A, FakeSupabase, override_auth

TENANT_B = "b1000000-0000-4000-8000-000000000001"
CUSTOMER_A = "a3000000-0000-4000-8000-000000000001"
CUSTOMER_B = "b3000000-0000-4000-8000-000000000001"


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _fake(role: str = "RECEPTIONIST") -> FakeSupabase:
    fake = FakeSupabase(role=role)
    fake.rows["customers"] = [
        {"id": CUSTOMER_A, "tenant_id": str(TENANT_A), "full_name": "Tutor A", "phone_e164": "+5511999990001", "address_line": None},
        {"id": CUSTOMER_B, "tenant_id": TENANT_B, "full_name": "Tutor B", "phone_e164": "+5511999990002", "address_line": "Rua do outro tenant, 1"},
    ]
    return fake


# --- API ------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_staff_can_set_and_clear_the_customer_address(client: AsyncClient) -> None:
    fake = _fake()
    override_auth(fake)
    response = await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_A}", json={"address_line": "  Rua das Flores, 10, apto 21  "})
    assert response.status_code == 200
    assert response.json()["address_line"] == "Rua das Flores, 10, apto 21"
    assert fake.rows["customers"][0]["address_line"] == "Rua das Flores, 10, apto 21"
    cleared = await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_A}", json={"address_line": None})
    assert cleared.status_code == 200
    assert fake.rows["customers"][0]["address_line"] is None


@pytest.mark.asyncio
async def test_address_update_is_scoped_to_the_active_tenant(client: AsyncClient) -> None:
    fake = _fake()
    override_auth(fake)
    response = await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_B}", json={"address_line": "Rua invasora, 99"})
    assert response.status_code == 404
    assert fake.rows["customers"][1]["address_line"] == "Rua do outro tenant, 1"


@pytest.mark.asyncio
async def test_address_update_validates_input_and_role(client: AsyncClient) -> None:
    override_auth(_fake())
    assert (await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_A}", json={"address_line": "abc"})).status_code == 422
    assert (await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_A}", json={"address_line": "x" * 501})).status_code == 422
    assert (await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_A}", json={"full_name": "Outro"})).status_code == 422
    override_auth(_fake(role="PROFESSIONAL"))
    assert (await client.patch(f"/api/v1/tenants/{TENANT_A}/customers/{CUSTOMER_A}", json={"address_line": "Rua das Flores, 10"})).status_code == 403


@pytest.mark.asyncio
async def test_customer_can_be_created_with_an_address(client: AsyncClient) -> None:
    fake = _fake()
    override_auth(fake)
    response = await client.post(f"/api/v1/tenants/{TENANT_A}/customers", json={"full_name": "Novo", "phone_e164": "+5511999990003", "address_line": "Rua Nova, 5"})
    assert response.status_code == 201
    assert fake.inserted[-1][1]["address_line"] == "Rua Nova, 5"
    assert fake.inserted[-1][1]["tenant_id"] == str(TENANT_A)


# --- AI remembers the address after a confirmed booking ---------------------------------------

def test_remember_address_updates_only_this_tenants_customer() -> None:
    fake = _fake()
    _remember_address(fake, TENANT_A, CUSTOMER_A, "  Rua das Flores, 10, apto 21 ")
    assert fake.rows["customers"][0]["address_line"] == "Rua das Flores, 10, apto 21"
    assert fake.rows["customers"][1]["address_line"] == "Rua do outro tenant, 1"
    _remember_address(fake, TENANT_A, CUSTOMER_B, "Rua invasora, 99")  # customer of another tenant: no effect
    assert fake.rows["customers"][1]["address_line"] == "Rua do outro tenant, 1"


def test_remember_address_ignores_empty_values_and_never_raises() -> None:
    fake = _fake()
    for value in (None, "", "abc", 123):
        _remember_address(fake, TENANT_A, CUSTOMER_A, value)
    _remember_address(fake, TENANT_A, None, "Rua das Flores, 10")
    assert fake.rows["customers"][0]["address_line"] is None

    class Broken:
        def table(self, _name: str) -> object:
            raise RuntimeError("db down")

    _remember_address(Broken(), TENANT_A, CUSTOMER_A, "Rua das Flores, 10")  # must not raise


class _RpcFake(FakeSupabase):
    def rpc(self, _name: str, _args: dict[str, object]) -> object:
        class Call:
            def execute(self) -> SimpleNamespace:
                return SimpleNamespace(data=[{"id": "appointment-1"}])

        return Call()


@pytest.mark.asyncio
async def test_confirming_a_pickup_saves_the_address_on_the_customer() -> None:
    fake = _RpcFake()
    fake.rows["customers"] = [{"id": CUSTOMER_A, "tenant_id": str(TENANT_A), "full_name": "Tutor A", "phone_e164": "+5511999990001", "address_line": None}]
    expiry = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    conversation = {"id": "conversation-a", "pending_appointment_expires_at": expiry, "pending_appointment": {"kind": "ADD_PICKUP", "appointment_id": "appointment-1", "customer_id": CUSTOMER_A, "pickup_address": "Rua das Flores, 10, apto 21"}}
    reply, handoff = await process_customer_message(tenant_id=TENANT_A, conversation=conversation, text="sim", agent=WhatsAppAgent(service_client_factory=lambda: fake))
    assert "Leva e traz incluído" in reply and handoff is False
    assert fake.rows["customers"][0]["address_line"] == "Rua das Flores, 10, apto 21"


@pytest.mark.asyncio
async def test_booking_without_pickup_does_not_touch_the_address() -> None:
    fake = _RpcFake()
    fake.rows["customers"] = [{"id": CUSTOMER_A, "tenant_id": str(TENANT_A), "full_name": "Tutor A", "phone_e164": "+5511999990001", "address_line": "Endereço antigo, 1"}]
    expiry = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    pending = {"service_id": "a5000000-0000-4000-8000-000000000001", "customer_id": CUSTOMER_A, "pet_id": None, "professional_id": None, "starts_at": "2030-01-01T13:00:00+00:00", "ends_at": "2030-01-01T14:00:00+00:00", "requires_pickup": False, "pickup_address": None}
    conversation = {"id": "conversation-a", "pending_appointment_expires_at": expiry, "pending_appointment": pending}
    await process_customer_message(tenant_id=TENANT_A, conversation=conversation, text="sim", agent=WhatsAppAgent(service_client_factory=lambda: fake))
    assert fake.rows["customers"][0]["address_line"] == "Endereço antigo, 1"
