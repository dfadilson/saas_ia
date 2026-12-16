from functools import lru_cache
from typing import Any, Callable
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientError, PyJWTError
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator
from supabase import Client

from app.core.config import Settings, get_settings
from app.core.database import execute_query
from app.core.supabase import get_user_supabase_client

bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")
_ALLOWED_ASYMMETRIC_ALGORITHMS = {"ES256", "RS256", "EdDSA"}


class AuthenticatedUser(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sub: UUID
    exp: int
    iss: str
    aud: str | list[str]
    role: str
    aal: str | None = None
    email: str | None = None
    amr: list[dict[str, Any]] = Field(default_factory=list)
    access_token: str = Field(repr=False, exclude=True)

    @field_validator("amr")
    @classmethod
    def validate_amr(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if any(not isinstance(item.get("method"), str) for item in value):
            raise ValueError("Invalid authentication method claim")
        return value


class TenantContext(BaseModel):
    tenant_id: UUID
    name: str
    vertical_type: str
    enabled_modules: dict[str, StrictBool]
    role: str


def get_access_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return credentials.credentials


@lru_cache(maxsize=8)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_jwk_set=True, timeout=5)


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        if algorithm == "HS256":
            if settings.SUPABASE_JWT_SECRET is None:
                raise PyJWTError("Legacy HS256 signing secret is not configured")
            signing_key: Any = settings.SUPABASE_JWT_SECRET.get_secret_value()
        elif algorithm in _ALLOWED_ASYMMETRIC_ALGORITHMS:
            signing_key = _jwks_client(settings.supabase_jwks_url).get_signing_key_from_jwt(token).key
        else:
            raise PyJWTError("Unsupported JWT signing algorithm")

        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[algorithm],
            audience="authenticated",
            issuer=settings.supabase_issuer,
            options={"require": ["sub", "exp", "iss", "aud", "role"]},
        )
        if not isinstance(claims.get("sub"), str):
            raise PyJWTError("Invalid JWT subject")
        if claims.get("role") != "authenticated":
            raise PyJWTError("JWT is not an authenticated user token")
        if claims.get("aal") is not None and not isinstance(claims["aal"], str):
            raise PyJWTError("Invalid assurance-level claim")
        if not isinstance(claims.get("amr", []), list):
            raise PyJWTError("Invalid authentication-method claim")
        return claims
    except (PyJWTError, PyJWKClientError, ValidationError, ValueError, TypeError, OSError) as exc:
        raise ValueError("Invalid access token") from exc


def get_current_user(
    access_token: str = Depends(get_access_token),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    try:
        claims = decode_access_token(access_token, settings)
        claims["access_token"] = access_token
        return AuthenticatedUser.model_validate(claims)
    except (ValueError, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


def get_authenticated_supabase(
    access_token: str = Depends(get_access_token),
) -> Client:
    return get_user_supabase_client(access_token)


def get_tenant_context(
    tenant_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> TenantContext:
    memberships = execute_query(
        client.table("tenant_memberships")
        .select("role,is_active")
        .eq("tenant_id", str(tenant_id))
        .eq("user_id", str(current_user.sub))
        .eq("is_active", True)
        .limit(1),
        operation="resolve_tenant_membership",
    )
    role = memberships[0]["role"] if memberships else None
    if role != "TENANT_ADMIN" and current_user.aal == "aal2":
        # A PLATFORM_OWNER with MFA acts as administrator in every active tenant (RLS mirrors this rule).
        if "PLATFORM_OWNER" in get_platform_roles(current_user=current_user, client=client):
            role = "TENANT_ADMIN"
    if role is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant access denied")

    tenants = execute_query(
        client.table("tenants")
        .select("id,name,vertical_type,enabled_modules,is_active")
        .eq("id", str(tenant_id))
        .eq("is_active", True)
        .limit(1),
        operation="resolve_tenant",
    )
    if not tenants:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant access denied")

    tenant = tenants[0]
    return TenantContext(
        tenant_id=tenant_id,
        name=tenant["name"],
        vertical_type=tenant["vertical_type"],
        enabled_modules=tenant.get("enabled_modules") or {},
        role=role,
    )


def get_platform_roles(
    current_user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> list[str]:
    rows = execute_query(
        client.table("platform_users")
        .select("role")
        .eq("user_id", str(current_user.sub))
        .eq("is_active", True),
        operation="resolve_platform_roles",
    )
    return [row["role"] for row in rows]


def require_roles(allowed_roles: set[str] | frozenset[str]) -> Callable[..., TenantContext]:
    def dependency(context: TenantContext = Depends(get_tenant_context)) -> TenantContext:
        if context.role not in allowed_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return context

    return dependency


def require_platform_roles(allowed_roles: set[str] | frozenset[str]) -> Callable[..., list[str]]:
    def dependency(roles: list[str] = Depends(get_platform_roles)) -> list[str]:
        if not set(roles).intersection(allowed_roles):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient platform role")
        return roles

    return dependency


def require_mfa_aal2() -> Callable[..., AuthenticatedUser]:
    def dependency(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.aal != "aal2":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA required")
        return user

    return dependency


def require_tenant_admin_mfa() -> Callable[..., TenantContext]:
    def dependency(
        user: AuthenticatedUser = Depends(get_current_user),
        context: TenantContext = Depends(get_tenant_context),
        platform_roles: list[str] = Depends(get_platform_roles),
    ) -> TenantContext:
        if (
            context.role == "TENANT_ADMIN" or "PLATFORM_OWNER" in platform_roles
        ) and user.aal != "aal2":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA required")
        return context

    return dependency


def require_module(module_name: str) -> Callable[..., TenantContext]:
    def dependency(context: TenantContext = Depends(get_tenant_context)) -> TenantContext:
        if context.enabled_modules.get(module_name) is not True:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Module is not enabled")
        return context

    return dependency
