from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    APP_ENV: Literal["development", "test", "production"] = "production"
    ENABLE_API_DOCS: bool = False
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: SecretStr
    SUPABASE_SERVICE_ROLE_KEY: SecretStr
    SUPABASE_JWT_SECRET: SecretStr | None = None
    CORS_ORIGINS: str = ""
    GEMINI_API_KEY: SecretStr | None = None
    # Production pins this in Easypanel. Since 2026-12-01 "gemini-2.5-flash" is silently routed to gemini-3.5-flash-lite, so the default is explicit.
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_CHAT_TIMEOUT_SECONDS: float = Field(default=45.0, gt=0, le=120)
    # Used only to ESTIMATE the AI cost shown in the platform admin (set them to the model's current price list).
    AI_PRICE_INPUT_USD_PER_MILLION: float = Field(default=0.30, ge=0)
    AI_PRICE_OUTPUT_USD_PER_MILLION: float = Field(default=2.50, ge=0)
    # Implicit-cache hits are billed at a fraction of the input price (assumed 10%; confirm on the Google price list).
    AI_PRICE_CACHED_INPUT_USD_PER_MILLION: float = Field(default=0.03, ge=0)
    AI_USD_BRL_RATE: float = Field(default=6.0, gt=0)
    EVOLUTION_API_BASE_URL: str | None = None
    EVOLUTION_API_GLOBAL_KEY: SecretStr | None = None
    # URL que a Evolution API usa para chamar este backend (rede interna do Easypanel ou URL pública).
    EVOLUTION_WEBHOOK_URL: str | None = None
    INTERNAL_API_TOKEN: SecretStr | None = None
    # Behind Cloudflare the visitor's address arrives in CF-Connecting-IP (honoured only from our own private proxy chain).
    TRUST_CF_CONNECTING_IP: bool = False
    # Per client IP, per minute. 0 turns the limit off. Webhook: failed authentications in 10 minutes before 429 (per IP+instance, and a larger per-IP budget).
    RATE_LIMIT_READ_PER_MINUTE: int = Field(default=300, ge=0)
    RATE_LIMIT_WRITE_PER_MINUTE: int = Field(default=120, ge=0)
    WEBHOOK_AUTH_FAILURES_PER_10_MIN: int = Field(default=20, ge=0)  # per (IP, instance): one misconfigured channel only blocks itself
    WEBHOOK_IP_FAILURES_PER_10_MIN: int = Field(default=200, ge=0)  # per IP, across instances: stops a scanner spraying random instance names
    LEAD_WEBHOOK_URL: str | None = None
    LEAD_WEBHOOK_SECRET: SecretStr | None = None
    LEAD_RATE_LIMIT_HMAC_KEY: SecretStr | None = None

    @field_validator("SUPABASE_URL")
    @classmethod
    def validate_supabase_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("SUPABASE_URL must be an absolute HTTP(S) URL")
        return normalized

    @field_validator("EVOLUTION_API_BASE_URL")
    @classmethod
    def validate_evolution_api_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("EVOLUTION_API_BASE_URL must be an absolute HTTP(S) URL")
        return normalized

    @field_validator("EVOLUTION_WEBHOOK_URL")
    @classmethod
    def validate_evolution_webhook_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.query or parsed.fragment:
            raise ValueError("EVOLUTION_WEBHOOK_URL must be an absolute HTTP(S) URL without query string")
        return normalized

    @field_validator("GEMINI_MODEL")
    @classmethod
    def validate_gemini_model(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("GEMINI_MODEL must not be empty")
        return normalized

    @field_validator("SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY")
    @classmethod
    def validate_supabase_keys(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Supabase API keys must not be empty")
        return value

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        if self.APP_ENV == "production":
            if urlparse(self.SUPABASE_URL).scheme != "https":
                raise ValueError("SUPABASE_URL must use HTTPS in production")
            if self.EVOLUTION_API_BASE_URL:
                evolution = urlparse(self.EVOLUTION_API_BASE_URL)
                # Plain HTTP is accepted only for an internal service name on the private Docker network
                # (a single-label host such as saas-core_evolution-api). Any public host must use HTTPS.
                internal_host = evolution.scheme == "http" and bool(evolution.hostname) and "." not in evolution.hostname and evolution.hostname != "localhost"
                if evolution.scheme != "https" and not internal_host:
                    raise ValueError("EVOLUTION_API_BASE_URL must use HTTPS in production (HTTP only for an internal service name)")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origins are forbidden in production")
            if self.LEAD_WEBHOOK_URL and urlparse(self.LEAD_WEBHOOK_URL).scheme != "https":
                raise ValueError("LEAD_WEBHOOK_URL must use HTTPS in production")
            if self.INTERNAL_API_TOKEN is not None and len(self.INTERNAL_API_TOKEN.get_secret_value().strip()) < 32:
                raise ValueError("INTERNAL_API_TOKEN must have at least 32 characters in production (generate one with: openssl rand -hex 32)")
        return self

    @property
    def cors_origins(self) -> list[str]:
        configured = [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]
        if configured:
            return configured
        allowed = ["https://zuxoia.iadeveloper.cloud", "https://cliente.iadeveloper.cloud", "https://app.iadeveloper.cloud"]
        if self.APP_ENV != "production":
            allowed.extend(["http://localhost:3000", "http://127.0.0.1:3000"])
        return allowed

    @property
    def supabase_issuer(self) -> str:
        return f"{self.SUPABASE_URL}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_issuer}/.well-known/jwks.json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
