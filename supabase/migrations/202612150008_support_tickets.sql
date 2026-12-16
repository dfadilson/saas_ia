-- Bloco J: support tickets opened by establishment staff and followed by the platform owner.
CREATE TABLE public.support_tickets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  created_by UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  created_by_email TEXT CHECK (created_by_email IS NULL OR length(created_by_email) <= 254),
  title TEXT NOT NULL CHECK (length(btrim(title)) BETWEEN 3 AND 120),
  description TEXT NOT NULL CHECK (length(btrim(description)) BETWEEN 3 AND 4000),
  status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'IN_PROGRESS', 'RESOLVED')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX support_tickets_created_idx ON public.support_tickets (created_at DESC);
CREATE INDEX support_tickets_tenant_creator_idx ON public.support_tickets (tenant_id, created_by, created_at DESC);

CREATE TRIGGER support_tickets_set_updated_at
  BEFORE UPDATE ON public.support_tickets
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.support_tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.support_tickets FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.support_tickets FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.support_tickets TO authenticated;
GRANT UPDATE (status) ON public.support_tickets TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.support_tickets TO service_role;

-- Staff: open a ticket as themselves and read only the tickets they opened.
CREATE POLICY support_tickets_insert_own ON public.support_tickets
  FOR INSERT TO authenticated
  WITH CHECK (created_by = auth.uid() AND public.is_tenant_member(tenant_id));
CREATE POLICY support_tickets_read_own ON public.support_tickets
  FOR SELECT TO authenticated
  USING (created_by = auth.uid() AND public.is_tenant_member(tenant_id));

-- Platform owner (MFA aal2): read every ticket and change its status.
CREATE POLICY support_tickets_owner_read ON public.support_tickets
  FOR SELECT TO authenticated
  USING (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2');
CREATE POLICY support_tickets_owner_update ON public.support_tickets
  FOR UPDATE TO authenticated
  USING (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2')
  WITH CHECK (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2');
