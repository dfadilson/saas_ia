from functools import lru_cache

from supabase import Client, create_client
from supabase.client import ClientOptions

from app.core.config import get_settings


def get_user_supabase_client(access_token: str) -> Client:
    """Create a user-scoped client so PostgREST evaluates the user's RLS policies."""
    settings = get_settings()
    return create_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_ANON_KEY.get_secret_value(),
        options=ClientOptions(headers={"Authorization": f"Bearer {access_token}"}),
    )


@lru_cache(maxsize=1)
def get_service_supabase_client() -> Client:
    """Return the privileged client for tightly scoped system operations only.

    Use for webhook ingress and instance/tenant resolution before a user session
    exists, Auth Admin invitations/provisioning, trusted audit_logs writes, and
    X-Internal-Token catalog reads. Catalog queries must filter every table by the
    tenant_id authenticated by that internal credential. This key bypasses RLS;
    never use it for ordinary tenant CRUD, return it to clients, or log it.
    """
    settings = get_settings()
    return create_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_SERVICE_ROLE_KEY.get_secret_value(),
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
