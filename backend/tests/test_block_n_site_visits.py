"""Bloco N: anonymous visit counters for the public sites (synthetic data only)."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.api.v1.endpoints.site_visits as visits_endpoint
from app.core.supabase import get_service_supabase_client
from app.main import app
from app.services.site_visits import classify_source, clean_campaign, summarize, today_brazil
from test_api_security import FakeSupabase, make_user, override_auth


class VisitDatabase:
    """Service-role fake: records record_site_visit calls and serves site_visit_daily rows."""

    def __init__(self, rows: list[dict[str, object]] | None = None, *, fail: bool = False) -> None:
        self.rows, self.fail, self.calls = rows or [], fail, []

    def rpc(self, name: str, arguments: dict[str, object]):
        db = self

        class Call:
            def execute(self):
                if db.fail:
                    raise RuntimeError("database down")
                db.calls.append((name, arguments))
                return SimpleNamespace(data=None)

        return Call()

    def table(self, name: str):
        assert name == "site_visit_daily"
        db = self

        class Query:
            def select(self, *_a): return self
            def gte(self, *_a): return self
            def limit(self, *_a): return self
            def execute(self): return SimpleNamespace(data=list(db.rows))

        return Query()


@pytest_asyncio.fixture
async def client():
    app.dependency_overrides.clear()
    visits_endpoint._recent.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()
    visits_endpoint._recent.clear()


# --- Source classification ---

@pytest.mark.parametrize(("utm", "referrer", "expected"), [
    ("Instagram", "", "instagram"),
    ("ig", "", "instagram"),
    ("story_dezembro", "l.instagram.com", "story_dezembro"),  # UTM wins over the referrer
    (None, "l.instagram.com", "instagram"),
    (None, "www.instagram.com", "instagram"),
    (None, "www.google.com.br", "busca"),
    (None, "news.google.com", "busca"),
    (None, "wa.me", "whatsapp"),
    (None, "api.whatsapp.com", "whatsapp"),
    (None, "t.co", "x"),
    (None, "", "direto"),
    (None, None, "direto"),
    (None, "zuxoia.iadeveloper.cloud", "direto"),  # our own sites are not a traffic source
    (None, "cliente.iadeveloper.cloud", "direto"),
    (None, "exemplo.com.br", "outros"),
    (None, "notgoogle.com", "outros"),
    (None, "box.com", "outros"),
    ("<script>alert(1)</script>", "wa.me", "whatsapp"),  # unsafe UTM is ignored, referrer is used
    ("a" * 41, "", "direto"),  # too long to be a safe label
])
def test_classify_source(utm: str | None, referrer: str | None, expected: str) -> None:
    assert classify_source(utm, referrer) == expected


def test_clean_campaign_accepts_safe_labels_only() -> None:
    assert clean_campaign("Lancamento Natal") == "lancamento-natal"
    assert clean_campaign("<b>x</b>") == ""
    assert clean_campaign(None) == ""


# --- Public beacon ---

@pytest.mark.asyncio
async def test_beacon_records_normalized_visit_without_personal_data(client: AsyncClient) -> None:
    db = VisitDatabase()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    response = await client.post("/api/v1/public/visits", json={"site": "zuxoia", "utm_source": "IG", "utm_campaign": "Reels Natal", "referrer_host": "l.instagram.com", "is_new_visitor": True})
    assert response.status_code == 204
    assert db.calls == [("record_site_visit", {"p_site": "zuxoia", "p_source": "instagram", "p_campaign": "reels-natal", "p_is_new_visitor": True})]


@pytest.mark.asyncio
async def test_beacon_without_utm_uses_referrer_and_defaults_to_returning_visitor(client: AsyncClient) -> None:
    db = VisitDatabase()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    response = await client.post("/api/v1/public/visits", json={"site": "cliente", "referrer_host": "www.google.com"})
    assert response.status_code == 204
    assert db.calls[0][1] == {"p_site": "cliente", "p_source": "busca", "p_campaign": "", "p_is_new_visitor": False}


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    {"site": "app"},  # unknown site
    {"site": "zuxoia", "ip": "203.0.113.9"},  # extra fields are rejected, so nothing personal can be sent
    {"site": "zuxoia", "utm_source": "x" * 61},
])
async def test_beacon_rejects_invalid_payloads(client: AsyncClient, body: dict[str, object]) -> None:
    db = VisitDatabase()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    assert (await client.post("/api/v1/public/visits", json=body)).status_code == 422
    assert db.calls == []


@pytest.mark.asyncio
async def test_beacon_never_breaks_the_page_when_the_database_fails(client: AsyncClient) -> None:
    app.dependency_overrides[get_service_supabase_client] = lambda: VisitDatabase(fail=True)
    assert (await client.post("/api/v1/public/visits", json={"site": "zuxoia"})).status_code == 204


@pytest.mark.asyncio
async def test_beacon_has_a_global_flood_budget(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    db = VisitDatabase()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    monkeypatch.setattr(visits_endpoint, "_MAX_BEACONS_PER_MINUTE", 2)
    statuses = [(await client.post("/api/v1/public/visits", json={"site": "zuxoia"})).status_code for _ in range(3)]
    assert statuses == [204, 204, 429]
    assert len(db.calls) == 2


# --- Summaries ---

def test_summarize_totals_series_and_sources() -> None:
    today = today_brazil()
    day = lambda back: (today - timedelta(days=back)).isoformat()  # noqa: E731
    rows = [
        {"day": day(0), "site": "zuxoia", "source": "instagram", "campaign": "reels", "visits": 10, "uniques": 8},
        {"day": day(0), "site": "zuxoia", "source": "direto", "campaign": "", "visits": 3, "uniques": 3},
        {"day": day(3), "site": "zuxoia", "source": "instagram", "campaign": "reels", "visits": 5, "uniques": 4},
        {"day": day(10), "site": "cliente", "source": "direto", "campaign": "", "visits": 7, "uniques": 6},
        {"day": day(45), "site": "zuxoia", "source": "instagram", "campaign": "", "visits": 99, "uniques": 99},  # outside 30 days
    ]
    summary = summarize(rows, today)
    assert summary["sites"]["zuxoia"]["today"] == {"visits": 13, "uniques": 11}
    assert summary["sites"]["zuxoia"]["last_7_days"] == {"visits": 18, "uniques": 15}
    assert summary["sites"]["zuxoia"]["last_30_days"] == {"visits": 18, "uniques": 15}
    assert summary["sites"]["cliente"]["last_7_days"] == {"visits": 0, "uniques": 0}
    assert summary["sites"]["cliente"]["last_30_days"] == {"visits": 7, "uniques": 6}
    assert len(summary["daily"]) == 30
    assert summary["daily"][-1] == {"day": day(0), "zuxoia_visits": 13, "zuxoia_uniques": 11, "cliente_visits": 0, "cliente_uniques": 0}
    assert summary["daily"][0]["day"] == day(29)
    assert summary["sources"]["today"][0] == {"site": "zuxoia", "source": "instagram", "campaign": "reels", "visits": 10, "uniques": 8}
    assert [item["source"] for item in summary["sources"]["last_7_days"]] == ["instagram", "direto"]
    assert {item["site"] for item in summary["sources"]["last_30_days"]} == {"zuxoia", "cliente"}


# --- Admin endpoint access ---

@pytest.mark.asyncio
async def test_platform_owner_with_mfa_reads_visit_summary(client: AsyncClient) -> None:
    rows = [{"day": today_brazil().isoformat(), "site": "zuxoia", "source": "instagram", "campaign": "", "visits": 4, "uniques": 3}]
    override_auth(FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"]), user=make_user(aal="aal2"))
    app.dependency_overrides[get_service_supabase_client] = lambda: VisitDatabase(rows)
    response = await client.get("/api/v1/platform/site-visits")
    assert response.status_code == 200
    assert response.json()["sites"]["zuxoia"]["today"] == {"visits": 4, "uniques": 3}


@pytest.mark.asyncio
async def test_platform_owner_without_mfa_cannot_read_visits(client: AsyncClient) -> None:
    override_auth(FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"]), user=make_user(aal="aal1"))
    app.dependency_overrides[get_service_supabase_client] = lambda: VisitDatabase()
    assert (await client.get("/api/v1/platform/site-visits")).status_code == 403


@pytest.mark.asyncio
async def test_tenant_admin_cannot_read_platform_visits(client: AsyncClient) -> None:
    override_auth(FakeSupabase(role="TENANT_ADMIN"), user=make_user(aal="aal2"))
    app.dependency_overrides[get_service_supabase_client] = lambda: VisitDatabase()
    assert (await client.get("/api/v1/platform/site-visits")).status_code == 403
