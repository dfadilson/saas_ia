"""Administrator rows in Equipe: who may list, deactivate and delete tenant administrators (synthetic data only)."""
import pytest
from httpx import AsyncClient

from app.main import app
from test_api_security import TENANT_A, USER_A
from test_member_deletion import EMPLOYEE, FakeAdminSupabase, add_member, client, members_of, prepare, url  # noqa: F401

LIST_URL = f"/api/v1/tenants/{TENANT_A}/members"


@pytest.mark.asyncio
async def test_tenant_admin_deletes_another_tenant_admin(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="TENANT_ADMIN")
    add_member(fake, role="TENANT_ADMIN")
    audits = prepare(fake, monkeypatch, aal="aal2")
    response = await client.delete(url())
    assert response.status_code == 204
    assert members_of(fake, str(TENANT_A)) == []
    assert [a["action"] for a in audits] == ["tenant_member.delete"]
    assert [row["user_id"] for row in fake.rows["tenant_memberships"]] == [str(USER_A)]  # the actor stays


@pytest.mark.asyncio
async def test_manager_cannot_deactivate_or_delete_a_tenant_admin(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake, role="TENANT_ADMIN")
    audits = prepare(fake, monkeypatch)
    assert (await client.patch(url(), json={"is_active": False})).status_code == 403
    assert (await client.delete(url())).status_code == 403
    assert members_of(fake, str(TENANT_A))[0]["is_active"] is True
    assert audits == []


@pytest.mark.asyncio
async def test_tenant_admin_deactivates_another_tenant_admin_but_cannot_change_the_role(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="TENANT_ADMIN")
    add_member(fake, role="TENANT_ADMIN")
    prepare(fake, monkeypatch, aal="aal2")
    assert (await client.patch(url(), json={"role": "MANAGER"})).status_code == 403
    assert members_of(fake, str(TENANT_A))[0]["role"] == "TENANT_ADMIN"
    assert (await client.patch(url(), json={"is_active": False})).status_code == 200
    assert members_of(fake, str(TENANT_A))[0]["is_active"] is False


@pytest.mark.asyncio
async def test_nobody_can_change_their_own_membership(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="TENANT_ADMIN")
    prepare(fake, monkeypatch, aal="aal2")
    assert (await client.patch(url(USER_A), json={"is_active": False})).status_code == 403
    assert (await client.delete(url(USER_A))).status_code == 403
    assert fake.rows["tenant_memberships"][0]["is_active"] is True


@pytest.mark.asyncio
async def test_tenant_admin_sees_admin_rows_but_manager_does_not(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    admin_fake = FakeAdminSupabase(role="TENANT_ADMIN")
    add_member(admin_fake, role="TENANT_ADMIN")
    add_member(admin_fake, role="TENANT_ADMIN", tenant="b1000000-0000-4000-8000-000000000001")  # other tenant, never listed
    prepare(admin_fake, monkeypatch, aal="aal2")
    rows = (await client.get(LIST_URL)).json()
    assert {row["role"] for row in rows} == {"TENANT_ADMIN"}
    assert {row["tenant_id"] for row in rows} == {str(TENANT_A)}
    assert len(rows) == 2
    app.dependency_overrides.clear()

    manager_fake = FakeAdminSupabase(role="MANAGER")
    add_member(manager_fake, role="TENANT_ADMIN")
    add_member(manager_fake, role="RECEPTIONIST")
    prepare(manager_fake, monkeypatch)
    rows = (await client.get(LIST_URL)).json()
    assert "TENANT_ADMIN" not in {row["role"] for row in rows}
