-- The service_role bypasses RLS, so keep object privileges scoped to the
-- trusted system flows that use the service client (audit, WhatsApp, catalog).
GRANT USAGE ON SCHEMA public TO service_role;

-- Audit writes from FastAPI and the WhatsApp agent.
GRANT SELECT, INSERT ON TABLE public.audit_logs TO service_role;

-- WhatsApp webhook ingress and AI agent context/state management.
GRANT SELECT ON TABLE public.whatsapp_channels TO service_role;
GRANT SELECT, INSERT ON TABLE public.messages TO service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE public.customers TO service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE public.conversations TO service_role;
GRANT SELECT ON TABLE public.tenants TO service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE public.pets TO service_role;
GRANT SELECT ON TABLE public.services TO service_role;
GRANT SELECT ON TABLE public.knowledge_base_entries TO service_role;

-- The internal catalog endpoints and quote resolver are read-only.
GRANT SELECT ON TABLE
  public.service_variants,
  public.tenant_breeds,
  public.breed_service_rules
TO service_role;

-- Appointment creation from WhatsApp is performed through this narrowly
-- scoped SECURITY DEFINER RPC; no direct appointments table grant is needed.
GRANT EXECUTE ON FUNCTION public.create_appointment_if_available(
  UUID, UUID, UUID, UUID, UUID, TIMESTAMPTZ, TIMESTAMPTZ, BOOLEAN, TEXT, TEXT, TEXT
) TO service_role;
