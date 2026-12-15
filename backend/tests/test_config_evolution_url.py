"""Production rule for EVOLUTION_API_BASE_URL: HTTPS, or HTTP only for an internal single-label service name (synthetic values)."""
import pytest

from app.core.config import Settings


def build(url: str) -> Settings:
    return Settings(_env_file=None, APP_ENV="production", SUPABASE_URL="https://unit-test.supabase.invalid", SUPABASE_ANON_KEY="anon", SUPABASE_SERVICE_ROLE_KEY="service", EVOLUTION_API_BASE_URL=url)  # type: ignore[call-arg]


@pytest.mark.parametrize("url", ["https://evolution.example.invalid", "https://saas-core_evolution-api:8080", "http://saas-core_evolution-api:8080"])
def test_allowed_evolution_urls_in_production(url: str) -> None:
    assert build(url).EVOLUTION_API_BASE_URL == url


@pytest.mark.parametrize("url", ["http://evolution.example.invalid", "http://203.0.113.10:8080", "http://localhost:8080", "http://api.internal.example.invalid"])
def test_public_or_local_http_evolution_urls_are_rejected_in_production(url: str) -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        build(url)
