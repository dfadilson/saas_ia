"""Every pet belongs to one tutor and is never duplicated, by the AI or by staff (synthetic data only)."""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services.ai_agent import PetShopAIAgent
from app.services.pet_names import normalize_species, pick_pet, pet_key
from test_api_security import TENANT_A, FakeSupabase, override_auth

TENANT_B = "b1000000-0000-4000-8000-000000000001"
CUSTOMER = "c0000000-0000-4000-8000-000000000001"
OTHER_CUSTOMER = "c0000000-0000-4000-8000-000000000002"


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def pet(name: str, *, tenant: str = str(TENANT_A), customer: str = CUSTOMER, size: str | None = None, breed: str | None = None, created: str = "2026-12-15T19:00:00Z", pet_id: str | None = None) -> dict[str, object]:
    return {"id": pet_id or f"pet-{name}-{created}-{tenant[:2]}", "tenant_id": tenant, "customer_id": customer, "name": name, "species": "DOG", "breed": breed, "size": size, "created_at": created}


def test_pet_names_match_ignoring_case_accents_and_spaces() -> None:
    assert pet_key("  Séiya ") == pet_key("seiya")
    assert pick_pet([pet("Seiya")], " SEIYA")["name"] == "Seiya"  # type: ignore[index]
    assert pick_pet([pet("Seiya")], "Thor") is None and pick_pet([pet("Seiya")], "  ") is None
    assert normalize_species("Cachorro") == "DOG" and normalize_species("gato") == "CAT"


def test_legacy_duplicates_resolve_to_the_most_complete_then_oldest_record() -> None:
    bare = pet("Seiya", created="2026-12-15T19:00:00Z", pet_id="bare")
    complete = pet("Seiya", size="MEDIUM", breed="Husky Siberiano", created="2026-12-15T19:30:00Z", pet_id="complete")
    assert pick_pet([bare, complete], "seiya")["id"] == "complete"  # type: ignore[index]
    older, newer = pet("Thor", created="2026-12-01T00:00:00Z", pet_id="older"), pet("Thor", created="2026-12-02T00:00:00Z", pet_id="newer")
    assert pick_pet([newer, older], "Thor")["id"] == "older"  # type: ignore[index]


def agent_with(fake: FakeSupabase) -> PetShopAIAgent:
    fake.rows["customers"] = [{"id": CUSTOMER, "tenant_id": str(TENANT_A), "full_name": "Cliente WhatsApp", "phone_e164": "+5511999990001", "lgpd_consent_at": None}]
    fake.rows["conversations"] = [{"id": "conversation-a", "tenant_id": str(TENANT_A), "customer_id": CUSTOMER, "pet_id": None}]
    return PetShopAIAgent(service_client_factory=lambda: fake)


CONVERSATION = {"id": "conversation-a", "customer_id": CUSTOMER, "pet_id": None}


def test_ai_links_a_new_pet_to_the_tutor_of_the_conversation() -> None:
    fake = FakeSupabase()
    fake.rows["pets"] = []
    result = agent_with(fake)._upsert_customer_and_pet(TENANT_A, CONVERSATION, {"pet_name": "Seiya", "species": "cachorro", "breed": "Husky Siberiano"})
    assert result == {"saved": True, "pet_saved": True}
    created = [row for table, row in fake.inserted if table == "pets"]
    assert len(created) == 1
    assert created[0]["customer_id"] == CUSTOMER and created[0]["tenant_id"] == str(TENANT_A) and created[0]["species"] == "DOG"


def test_ai_reuses_an_existing_pet_instead_of_creating_a_duplicate() -> None:
    fake = FakeSupabase()
    fake.rows["pets"] = [pet("Seiya", pet_id="existing")]
    result = agent_with(fake)._upsert_customer_and_pet(TENANT_A, CONVERSATION, {"pet_name": "seiya", "species": "DOG", "breed": "Husky Siberiano"})
    assert result["pet_saved"] is True
    assert [row for table, row in fake.inserted if table == "pets"] == []
    assert fake.rows["pets"][0]["breed"] == "Husky Siberiano"


def test_ai_does_not_reuse_a_same_named_pet_of_another_customer_or_tenant() -> None:
    fake = FakeSupabase()
    fake.rows["pets"] = [pet("Seiya", customer=OTHER_CUSTOMER, pet_id="other-customer"), pet("Seiya", tenant=TENANT_B, pet_id="other-tenant")]
    result = agent_with(fake)._upsert_customer_and_pet(TENANT_A, CONVERSATION, {"pet_name": "Seiya", "species": "cachorro"})
    assert result["pet_saved"] is True
    created = [row for table, row in fake.inserted if table == "pets"]
    assert len(created) == 1 and created[0]["customer_id"] == CUSTOMER


def test_ai_asks_for_species_when_a_new_pet_has_only_a_name() -> None:
    fake = FakeSupabase()
    fake.rows["pets"] = []
    result = agent_with(fake)._upsert_customer_and_pet(TENANT_A, CONVERSATION, {"pet_name": "Thor"})
    assert result["saved"] is True and result["pet_saved"] is False and "cachorro ou gato" in str(result["missing"])
    assert [row for table, row in fake.inserted if table == "pets"] == []


def test_name_is_optional_when_only_the_pet_is_informed() -> None:
    fake = FakeSupabase()
    fake.rows["pets"] = []
    result = agent_with(fake)._upsert_customer_and_pet(TENANT_A, CONVERSATION, {"pet_name": "Thor", "species": "gato"})
    assert result["pet_saved"] is True
    assert fake.rows["customers"][0]["full_name"] == "Cliente WhatsApp"


@pytest.mark.asyncio
async def test_staff_cannot_create_a_second_pet_with_the_same_name_for_a_tutor(client: AsyncClient) -> None:
    fake = FakeSupabase(role="RECEPTIONIST")
    fake.rows["pets"] = [pet("Seiya", pet_id="existing")]
    override_auth(fake)
    response = await client.post(f"/api/v1/tenants/{TENANT_A}/pets", json={"customer_id": CUSTOMER, "name": " seiya ", "species": "DOG"})
    assert response.status_code == 409
    assert [row for table, row in fake.inserted if table == "pets"] == []
    other = await client.post(f"/api/v1/tenants/{TENANT_A}/pets", json={"customer_id": OTHER_CUSTOMER, "name": "Seiya", "species": "DOG"})
    assert other.status_code == 201  # same name for a different tutor is fine
