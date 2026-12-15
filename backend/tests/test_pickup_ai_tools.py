from uuid import UUID

from app.integrations.whatsapp.agent import _existing_appointment, _tools_for_tenant

TENANT = UUID("a1000000-0000-4000-8000-000000000001")


class _Query:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.filters: dict[str, object] = {}

    def select(self, *_a: object) -> "_Query":
        return self

    def eq(self, column: str, value: object) -> "_Query":
        self.filters[column] = value
        return self

    def in_(self, column: str, values: list[str]) -> "_Query":
        self.filters[f"{column}__in"] = values
        return self

    def limit(self, *_a: object) -> "_Query":
        return self

    def execute(self) -> object:
        def matches(row: dict) -> bool:
            for key, value in self.filters.items():
                if key.endswith("__in"):
                    if row.get(key[:-4]) not in value:
                        return False
                elif row.get(key) != value:
                    return False
            return True

        return type("Result", (), {"data": [row for row in self.rows if matches(row)]})()


class _Db:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def table(self, _name: str) -> _Query:
        return _Query(self.rows)


ROW = {"id": "ap-1", "tenant_id": str(TENANT), "customer_id": "c-1", "service_id": "s-1", "pet_id": "p-1", "starts_at": "2026-12-16T14:00:00+00:00", "status": "CONFIRMED", "requires_pickup": False}


def test_existing_appointment_detects_same_customer_pet_service_and_time() -> None:
    assert _existing_appointment(_Db([ROW]), TENANT, "c-1", "s-1", "p-1", "2026-12-16T14:00:00+00:00")["id"] == "ap-1"


def test_existing_appointment_ignores_other_tenant_other_pet_and_canceled() -> None:
    other_tenant = {**ROW, "tenant_id": "a2000000-0000-4000-8000-000000000002"}
    other_pet = {**ROW, "pet_id": "p-2"}
    canceled = {**ROW, "status": "CANCELED"}
    for row in (other_tenant, other_pet, canceled):
        assert _existing_appointment(_Db([row]), TENANT, "c-1", "s-1", "p-1", "2026-12-16T14:00:00+00:00") is None


def test_pickup_tools_only_exposed_when_module_is_enabled() -> None:
    with_module = _tools_for_tenant({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}})
    without = _tools_for_tenant({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True}})
    assert "add_pickup_to_appointment" in {tool["name"] for tool in with_module}
    assert "add_pickup_to_appointment" not in {tool["name"] for tool in without}
    availability = next(tool for tool in without if tool["name"] == "check_availability")
    assert "requires_pickup" not in availability["parameters"]["properties"]
