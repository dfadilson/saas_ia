from typing import Any

from fastapi import APIRouter, Depends
from supabase import Client

from app.api.v1.schemas import MeRead
from app.core.database import execute_query
from app.security.auth import (
    AuthenticatedUser,
    get_authenticated_supabase,
    get_current_user,
    get_platform_roles,
)

router = APIRouter(tags=["identity"])


@router.get("/me", response_model=MeRead)
def get_me(
    user: AuthenticatedUser = Depends(get_current_user),
    platform_roles: list[str] = Depends(get_platform_roles),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    membership_rows = execute_query(
        client.table("tenant_memberships")
        .select("tenant_id,role")
        .eq("user_id", str(user.sub))
        .eq("is_active", True),
        operation="read_tenant_memberships",
    )

    tenants = []
    for membership in membership_rows:
        tenant_rows = execute_query(
            client.table("tenants")
            .select("id,name,timezone,vertical_type,enabled_modules")
            .eq("id", membership["tenant_id"])
            .eq("is_active", True)
            .limit(1),
            operation="read_membership_tenant",
        )
        if tenant_rows:
            tenant = tenant_rows[0]
            tenants.append(
                {
                    "tenant_id": tenant["id"],
                    "tenant_name": tenant["name"],
                    "timezone": tenant["timezone"],
                    "role": membership["role"],
                    "vertical_type": tenant["vertical_type"],
                    "enabled_modules": tenant.get("enabled_modules") or {},
                }
            )

    if "PLATFORM_OWNER" in platform_roles and user.aal == "aal2":
        # Platform owner (with MFA) can open and switch between every active tenant as administrator.
        own_ids = {str(item["tenant_id"]) for item in tenants}
        all_tenants = execute_query(
            client.table("tenants")
            .select("id,name,timezone,vertical_type,enabled_modules")
            .eq("is_active", True)
            .order("name"),
            operation="read_platform_owner_tenants",
        )
        tenants = [
            {
                "tenant_id": tenant["id"],
                "tenant_name": tenant["name"],
                "timezone": tenant["timezone"],
                "role": "TENANT_ADMIN",
                "vertical_type": tenant["vertical_type"],
                "enabled_modules": tenant.get("enabled_modules") or {},
                "via_platform": str(tenant["id"]) not in own_ids,
            }
            for tenant in all_tenants
        ]

    return {
        "user_id": user.sub,
        "platform_roles": platform_roles,
        "tenant_memberships": tenants,
    }
