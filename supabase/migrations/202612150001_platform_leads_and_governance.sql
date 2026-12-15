-- Public lead intake and hardened tenant member management.

CREATE TABLE public.platform_leads (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  contact_name TEXT NOT NULL CHECK (length(btrim(contact_name)) BETWEEN 2 AND 120),
  business_name TEXT NOT NULL CHECK (length(btrim(business_name)) BETWEEN 2 AND 120),
  email TEXT NOT NULL CHECK (length(email) <= 254),
  phone_e164 TEXT NOT NULL CHECK (phone_e164 ~ '^\+[1-9][0-9]{7,14}$'),
  city_state TEXT NOT NULL CHECK (length(btrim(city_state)) BETWEEN 2 AND 100),
  establishment_type TEXT NOT NULL CHECK (establishment_type IN ('PETSHOP', 'BARBERSHOP', 'SALON', 'CLINIC', 'OTHER')),
  employee_count TEXT NOT NULL CHECK (employee_count IN ('1', '2-5', '6-15', '16+')),
  interests TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
  notes TEXT CHECK (notes IS NULL OR length(notes) <= 1000),
  status TEXT NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW', 'CONTACTED', 'QUALIFIED', 'DISMISSED')),
  webhook_dispatched BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT platform_leads_interests_allowed CHECK (
    interests <@ ARRAY['WHATSAPP_AI', 'SCHEDULING_TEAM', 'PICKUP_DELIVERY']::TEXT[]
  )
);

CREATE INDEX platform_leads_status_created_idx
  ON public.platform_leads (status, created_at DESC);

CREATE TRIGGER platform_leads_set_updated_at
  BEFORE UPDATE ON public.platform_leads
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.platform_leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_leads FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.platform_leads FROM PUBLIC, anon, authenticated;
GRANT SELECT, UPDATE (status) ON public.platform_leads TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.platform_leads TO service_role;

CREATE POLICY platform_leads_owner_read ON public.platform_leads
  FOR SELECT TO authenticated
  USING (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2');
CREATE POLICY platform_leads_owner_update ON public.platform_leads
  FOR UPDATE TO authenticated
  USING (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2')
  WITH CHECK (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2');

-- Store only a keyed fingerprint of the visitor IP and keep rate accounting
-- atomic across API workers. The raw IP is never written to the database.
CREATE TABLE public.platform_lead_rate_limits (
  ip_fingerprint TEXT PRIMARY KEY CHECK (length(ip_fingerprint) = 64),
  window_started_at TIMESTAMPTZ NOT NULL,
  request_count INTEGER NOT NULL CHECK (request_count > 0),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX platform_lead_rate_limits_updated_idx
  ON public.platform_lead_rate_limits (updated_at);
ALTER TABLE public.platform_lead_rate_limits ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_lead_rate_limits FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.platform_lead_rate_limits FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.platform_lead_rate_limits TO service_role;

CREATE OR REPLACE FUNCTION public.consume_platform_lead_rate_limit(p_ip_fingerprint TEXT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  current_count INTEGER;
BEGIN
  IF p_ip_fingerprint IS NULL OR p_ip_fingerprint !~ '^[a-f0-9]{64}$' THEN
    RAISE EXCEPTION 'invalid rate limit fingerprint' USING ERRCODE = '22023';
  END IF;

  DELETE FROM public.platform_lead_rate_limits
  WHERE updated_at < now() - INTERVAL '1 day';

  INSERT INTO public.platform_lead_rate_limits (ip_fingerprint, window_started_at, request_count, updated_at)
  VALUES (p_ip_fingerprint, now(), 1, now())
  ON CONFLICT (ip_fingerprint) DO UPDATE SET
    window_started_at = CASE
      WHEN public.platform_lead_rate_limits.window_started_at <= now() - INTERVAL '15 minutes' THEN now()
      ELSE public.platform_lead_rate_limits.window_started_at
    END,
    request_count = CASE
      WHEN public.platform_lead_rate_limits.window_started_at <= now() - INTERVAL '15 minutes' THEN 1
      ELSE public.platform_lead_rate_limits.request_count + 1
    END,
    updated_at = now()
  RETURNING request_count INTO current_count;

  RETURN current_count <= 5;
END;
$$;
REVOKE ALL ON FUNCTION public.consume_platform_lead_rate_limit(TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.consume_platform_lead_rate_limit(TEXT) TO service_role;

-- Do not expose platform roles/admin memberships through tenant management.
CREATE OR REPLACE FUNCTION public.is_active_platform_user(p_tenant_id UUID, p_user_id UUID)
RETURNS BOOLEAN
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF public.is_platform_owner() AND auth.jwt() ->> 'aal' IS DISTINCT FROM 'aal2' THEN
    RETURN FALSE;
  END IF;
  IF NOT public.is_platform_owner()
    AND NOT public.has_tenant_role(p_tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]) THEN
    RETURN FALSE;
  END IF;

  RETURN EXISTS (
    SELECT 1
    FROM public.platform_users AS platform_user
    JOIN public.tenant_memberships AS membership
      ON membership.user_id = platform_user.user_id
    WHERE platform_user.user_id = p_user_id
      AND platform_user.is_active
      AND membership.tenant_id = p_tenant_id
  );
END;
$$;
REVOKE ALL ON FUNCTION public.is_active_platform_user(UUID, UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.is_active_platform_user(UUID, UUID) TO authenticated, service_role;

DROP POLICY tenant_memberships_read_self_or_tenant_admin_manager ON public.tenant_memberships;
CREATE POLICY tenant_memberships_read_self_or_tenant_admin_manager ON public.tenant_memberships
  FOR SELECT TO authenticated
  USING (
    user_id = auth.uid()
    OR (
      public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[])
      AND role <> 'TENANT_ADMIN'
      AND NOT public.is_active_platform_user(tenant_id, user_id)
    )
    OR (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2')
  );

DROP POLICY tenant_memberships_admin_manage ON public.tenant_memberships;
CREATE POLICY tenant_memberships_admin_manage ON public.tenant_memberships
  FOR ALL TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[])
    AND role <> 'TENANT_ADMIN'
    AND NOT public.is_active_platform_user(tenant_id, user_id)
    AND (
      NOT public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
      OR auth.jwt() ->> 'aal' = 'aal2'
    )
  )
  WITH CHECK (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[])
    AND role <> 'TENANT_ADMIN'
    AND NOT public.is_active_platform_user(tenant_id, user_id)
    AND (
      NOT public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
      OR auth.jwt() ->> 'aal' = 'aal2'
    )
  );
