from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.supabase import get_service_supabase_client
from app.main import app


class LeadQuery:
    def __init__(self, db: "LeadDatabase", table: str):
        self.db, self.table = db, table
        self.row = None
        self.update_values = None

    def insert(self, row): self.row = row; return self
    def update(self, values): self.update_values = values; return self
    def select(self, *_args): return self
    def eq(self, *_args): return self
    def execute(self):
        if self.row is not None:
            saved = {"id": "d0000000-0000-4000-8000-000000000001", "created_at": "2026-12-15T12:00:00Z", **self.row}
            self.db.leads.append(saved)
            return SimpleNamespace(data=[saved])
        if self.update_values:
            return SimpleNamespace(data=[])
        return SimpleNamespace(data=[])


class LeadRPC:
    def __init__(self, allowed: bool): self.allowed = allowed
    def execute(self): return SimpleNamespace(data=self.allowed)


class LeadDatabase:
    def __init__(self, allowed=True): self.allowed = allowed; self.leads = []; self.rate_checks = 0
    def table(self, name): assert name == "platform_leads"; return LeadQuery(self, name)
    def rpc(self, name, _args): assert name == "consume_platform_lead_rate_limit"; self.rate_checks += 1; return LeadRPC(self.allowed)


@pytest_asyncio.fixture
async def lead_client():
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()


def valid_payload(**overrides):
    return {"contact_name": "Maria Silva", "business_name": "Pet Sintético", "email": "maria@example.com", "phone": "(11) 99999-0000", "city_state": "São Paulo/SP", "establishment_type": "PETSHOP", "employee_count": "2-5", "interests": ["WHATSAPP_AI"], "notes": "", "website": "", **overrides}


@pytest.mark.asyncio
async def test_public_lead_is_persisted_with_normalized_phone(lead_client):
    db = LeadDatabase()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(update={"LEAD_WEBHOOK_URL": None, "LEAD_RATE_LIMIT_HMAC_KEY": None})
    response = await lead_client.post("/api/v1/public/leads", json=valid_payload())
    assert response.status_code == 202
    assert db.rate_checks == 1
    assert db.leads[0]["phone_e164"] == "+5511999990000"


@pytest.mark.asyncio
async def test_public_lead_honeypot_is_silently_discarded(lead_client):
    db = LeadDatabase()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    response = await lead_client.post("/api/v1/public/leads", json=valid_payload(website="bot filled"))
    assert response.status_code == 202
    assert db.rate_checks == 0
    assert db.leads == []


@pytest.mark.asyncio
async def test_public_lead_rate_limit_returns_429(lead_client):
    db = LeadDatabase(allowed=False)
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    response = await lead_client.post("/api/v1/public/leads", json=valid_payload())
    assert response.status_code == 429
    assert db.leads == []
