import re
from pathlib import Path

import pytest

from app.api.v1.endpoints import platform

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"


def _latest_create_tenant_function() -> str:
    candidates = sorted(path for path in MIGRATIONS.glob("*.sql") if "CREATE OR REPLACE FUNCTION public.create_tenant_for_platform_owner" in path.read_text(encoding="utf-8"))
    assert candidates, "migration defining create_tenant_for_platform_owner not found"
    return candidates[-1].read_text(encoding="utf-8")


def test_database_function_accepts_every_module_the_backend_sends() -> None:
    sql = _latest_create_tenant_function()
    allowed = set(re.search(r"module\.key NOT IN \(([^)]*)\)", sql).group(1).replace("'", "").replace(" ", "").split(","))  # type: ignore[union-attr]
    for vertical in ("PETSHOP", "BARBEARIA"):
        sent = set(platform._validate_modules(vertical, {}))
        assert sent <= allowed, f"{vertical}: the database function would reject {sent - allowed}"


@pytest.mark.parametrize("vertical", ["PETSHOP", "BARBEARIA"])
def test_validated_modules_are_all_booleans(vertical: str) -> None:
    assert all(isinstance(value, bool) for value in platform._validate_modules(vertical, {}).values())


def test_barbershop_keeps_the_service_catalog_and_never_gets_pet_modules() -> None:
    modules = platform._validate_modules("BARBEARIA", {})
    assert modules["services"] is True and modules["pets"] is False and modules["pickup_delivery"] is False
