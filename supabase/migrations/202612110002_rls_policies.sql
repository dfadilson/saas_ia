-- All tenant-owned tables are protected by RLS. Privileged service_role access
-- bypasses RLS and must remain confined to trusted backend operations.

CREATE FUNCTION public.is_platform_staff()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1
    FROM public.platform_users AS pu
    WHERE pu.user_id = auth.uid()
      AND pu.is_active
  );
$$;

CREATE FUNCTION public.is_platform_owner()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1
    FROM public.platform_users AS pu
    WHERE pu.user_id = auth.uid()
      AND pu.is_active
      AND pu.role = 'PLATFORM_OWNER'::public.platform_role
  );
$$;

CREATE FUNCTION public.is_tenant_member(p_tenant_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1
    FROM public.tenant_memberships AS tm
    JOIN public.tenants AS t ON t.id = tm.tenant_id
    WHERE tm.tenant_id = p_tenant_id
      AND tm.user_id = auth.uid()
      AND tm.is_active
      AND t.is_active
  );
$$;

CREATE FUNCTION public.has_tenant_role(p_tenant_id UUID, p_roles public.tenant_role[])
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1
    FROM public.tenant_memberships AS tm
    JOIN public.tenants AS t ON t.id = tm.tenant_id
    WHERE tm.tenant_id = p_tenant_id
      AND tm.user_id = auth.uid()
      AND tm.is_active
      AND t.is_active
      AND tm.role = ANY (p_roles)
  );
$$;

CREATE FUNCTION public.current_professional_id(p_tenant_id UUID)
RETURNS UUID
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT p.id
  FROM public.professionals AS p
  WHERE p.tenant_id = p_tenant_id
    AND p.user_id = auth.uid()
    AND p.is_active
    AND public.has_tenant_role(p_tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[])
  LIMIT 1;
$$;

-- Assignment checks use narrowly-scoped SECURITY DEFINER helpers to avoid
-- recursive RLS when a policy must inspect another RLS-protected table.
CREATE FUNCTION public.professional_assigned_to_customer(p_tenant_id UUID, p_customer_id UUID)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.appointments AS a
    JOIN public.professionals AS p ON p.tenant_id = a.tenant_id AND p.id = a.professional_id
    WHERE a.tenant_id = p_tenant_id AND a.customer_id = p_customer_id
      AND p.user_id = auth.uid() AND p.is_active
      AND public.has_tenant_role(p_tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[])
  );
$$;

CREATE FUNCTION public.professional_assigned_to_pet(p_tenant_id UUID, p_pet_id UUID)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.appointments AS a
    JOIN public.professionals AS p ON p.tenant_id = a.tenant_id AND p.id = a.professional_id
    WHERE a.tenant_id = p_tenant_id AND a.pet_id = p_pet_id
      AND p.user_id = auth.uid() AND p.is_active
      AND public.has_tenant_role(p_tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[])
  );
$$;

CREATE FUNCTION public.professional_assigned_to_service(p_tenant_id UUID, p_service_id UUID)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.appointments AS a
    JOIN public.professionals AS p ON p.tenant_id = a.tenant_id AND p.id = a.professional_id
    WHERE a.tenant_id = p_tenant_id AND a.service_id = p_service_id
      AND p.user_id = auth.uid() AND p.is_active
      AND public.has_tenant_role(p_tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[])
  );
$$;

CREATE FUNCTION public.professional_assigned_to_appointment(p_tenant_id UUID, p_appointment_id UUID)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.appointments AS a
    JOIN public.professionals AS p ON p.tenant_id = a.tenant_id AND p.id = a.professional_id
    WHERE a.tenant_id = p_tenant_id AND a.id = p_appointment_id
      AND p.user_id = auth.uid() AND p.is_active
      AND public.has_tenant_role(p_tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[])
  );
$$;

REVOKE ALL ON FUNCTION public.is_platform_staff() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_platform_owner() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_tenant_member(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.has_tenant_role(UUID, public.tenant_role[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.current_professional_id(UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.is_platform_staff() TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_platform_owner() TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_tenant_member(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.has_tenant_role(UUID, public.tenant_role[]) TO authenticated;
GRANT EXECUTE ON FUNCTION public.current_professional_id(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.professional_assigned_to_customer(UUID, UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.professional_assigned_to_pet(UUID, UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.professional_assigned_to_service(UUID, UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.professional_assigned_to_appointment(UUID, UUID) TO authenticated;
REVOKE ALL ON FUNCTION public.professional_assigned_to_customer(UUID, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.professional_assigned_to_pet(UUID, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.professional_assigned_to_service(UUID, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.professional_assigned_to_appointment(UUID, UUID) FROM PUBLIC;

ALTER TABLE public.platform_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_users FORCE ROW LEVEL SECURITY;
ALTER TABLE public.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tenants FORCE ROW LEVEL SECURITY;
ALTER TABLE public.tenant_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tenant_memberships FORCE ROW LEVEL SECURITY;
ALTER TABLE public.customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.customers FORCE ROW LEVEL SECURITY;
ALTER TABLE public.pets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pets FORCE ROW LEVEL SECURITY;
ALTER TABLE public.services ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.services FORCE ROW LEVEL SECURITY;
ALTER TABLE public.professionals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.professionals FORCE ROW LEVEL SECURITY;
ALTER TABLE public.appointments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.appointments FORCE ROW LEVEL SECURITY;
ALTER TABLE public.pickup_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pickup_deliveries FORCE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_base_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_base_entries FORCE ROW LEVEL SECURITY;
ALTER TABLE public.whatsapp_channels ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.whatsapp_channels FORCE ROW LEVEL SECURITY;
ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conversations FORCE ROW LEVEL SECURITY;
ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages FORCE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs FORCE ROW LEVEL SECURITY;

-- Remove any inherited/default API grants before granting the minimum API role.
REVOKE ALL ON public.platform_users, public.tenants, public.tenant_memberships,
  public.customers, public.pets, public.services, public.professionals,
  public.appointments, public.pickup_deliveries, public.knowledge_base_entries,
  public.whatsapp_channels, public.conversations, public.messages, public.audit_logs
  FROM anon, authenticated;

GRANT SELECT ON public.platform_users TO authenticated;
GRANT SELECT, UPDATE ON public.tenants TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.tenant_memberships TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.customers, public.pets,
  public.services, public.professionals, public.appointments,
  public.pickup_deliveries, public.knowledge_base_entries,
  public.conversations, public.messages TO authenticated;
-- Audit writes come only from trusted backend/system code, not user sessions.
GRANT SELECT ON public.audit_logs TO authenticated;

-- The secret hash is not exposed through the authenticated API role. Channel
-- provisioning/rotation is a backend-only operation using a hashed secret.
GRANT SELECT (id, tenant_id, provider, instance_name, is_active, created_at, updated_at)
  ON public.whatsapp_channels TO authenticated;
GRANT UPDATE (is_active) ON public.whatsapp_channels TO authenticated;

CREATE POLICY platform_users_read_self_or_owner ON public.platform_users
  FOR SELECT TO authenticated
  USING (user_id = auth.uid() OR public.is_platform_owner());
CREATE POLICY platform_users_owner_manage ON public.platform_users
  FOR ALL TO authenticated
  USING (public.is_platform_owner())
  WITH CHECK (public.is_platform_owner());

CREATE POLICY tenants_read_member_or_platform ON public.tenants
  FOR SELECT TO authenticated
  USING (public.is_tenant_member(id) OR public.is_platform_staff());
CREATE POLICY tenants_update_admin ON public.tenants
  FOR UPDATE TO authenticated
  USING (public.has_tenant_role(id, ARRAY['TENANT_ADMIN']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(id, ARRAY['TENANT_ADMIN']::public.tenant_role[]));
CREATE POLICY tenants_owner_manage ON public.tenants
  FOR ALL TO authenticated
  USING (public.is_platform_owner())
  WITH CHECK (public.is_platform_owner());

CREATE POLICY tenant_memberships_read_self_or_tenant_admin_manager ON public.tenant_memberships
  FOR SELECT TO authenticated
  USING (
    user_id = auth.uid()
    OR public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[])
    OR public.is_platform_owner()
  );
CREATE POLICY tenant_memberships_admin_manage ON public.tenant_memberships
  FOR ALL TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[]));
CREATE POLICY tenant_memberships_owner_manage ON public.tenant_memberships
  FOR ALL TO authenticated
  USING (public.is_platform_owner())
  WITH CHECK (public.is_platform_owner());

CREATE POLICY customers_read_staff_or_assigned ON public.customers
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR public.professional_assigned_to_customer(customers.tenant_id, customers.id)
  );
CREATE POLICY customers_create_staff ON public.customers
  FOR INSERT TO authenticated
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY customers_update_staff ON public.customers
  FOR UPDATE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY customers_delete_admin_manager ON public.customers
  FOR DELETE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE POLICY pets_read_staff_or_assigned ON public.pets
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR public.professional_assigned_to_pet(pets.tenant_id, pets.id)
  );
CREATE POLICY pets_create_staff ON public.pets
  FOR INSERT TO authenticated
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY pets_update_staff ON public.pets
  FOR UPDATE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY pets_delete_admin_manager ON public.pets
  FOR DELETE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE POLICY services_read_staff_or_assigned ON public.services
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR public.professional_assigned_to_service(services.tenant_id, services.id)
  );
CREATE POLICY services_manage_admin_manager ON public.services
  FOR ALL TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE POLICY professionals_read_tenant ON public.professionals
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR (user_id = auth.uid() AND public.has_tenant_role(tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[]))
  );
CREATE POLICY professionals_manage_admin_manager ON public.professionals
  FOR ALL TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE POLICY appointments_read_role_or_assignment ON public.appointments
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR professional_id = public.current_professional_id(tenant_id)
  );
CREATE POLICY appointments_create_staff ON public.appointments
  FOR INSERT TO authenticated
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY appointments_update_staff ON public.appointments
  FOR UPDATE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY appointments_delete_admin_manager ON public.appointments
  FOR DELETE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE POLICY pickup_read_role_or_assignment ON public.pickup_deliveries
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR public.professional_assigned_to_appointment(pickup_deliveries.tenant_id, pickup_deliveries.appointment_id)
    OR (
      driver_user_id = auth.uid()
      AND public.has_tenant_role(tenant_id, ARRAY['DRIVER']::public.tenant_role[])
    )
  );
CREATE POLICY pickup_create_admin_manager ON public.pickup_deliveries
  FOR INSERT TO authenticated
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));
CREATE POLICY pickup_update_staff_or_assigned_driver ON public.pickup_deliveries
  FOR UPDATE TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[])
    OR (
      driver_user_id = auth.uid()
      AND public.has_tenant_role(tenant_id, ARRAY['DRIVER']::public.tenant_role[])
    )
  )
  WITH CHECK (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[])
    OR (
      driver_user_id = auth.uid()
      AND public.has_tenant_role(tenant_id, ARRAY['DRIVER']::public.tenant_role[])
    )
  );
CREATE POLICY pickup_delete_admin_manager ON public.pickup_deliveries
  FOR DELETE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE FUNCTION public.guard_driver_pickup_update()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public, auth
AS $$
BEGIN
  IF public.has_tenant_role(OLD.tenant_id, ARRAY['DRIVER']::public.tenant_role[])
     AND OLD.driver_user_id = auth.uid()
     AND (
       NEW.id IS DISTINCT FROM OLD.id
       OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
       OR NEW.appointment_id IS DISTINCT FROM OLD.appointment_id
       OR NEW.driver_user_id IS DISTINCT FROM OLD.driver_user_id
       OR NEW.address_line IS DISTINCT FROM OLD.address_line
       OR NEW.notes IS DISTINCT FROM OLD.notes
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
     ) THEN
    RAISE EXCEPTION 'Drivers may only update pickup status' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER pickup_driver_update_guard BEFORE UPDATE ON public.pickup_deliveries
  FOR EACH ROW EXECUTE FUNCTION public.guard_driver_pickup_update();

CREATE POLICY knowledge_read_role ON public.knowledge_base_entries
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR (
      status = 'APPROVED'
      AND public.has_tenant_role(tenant_id, ARRAY['PROFESSIONAL']::public.tenant_role[])
    )
  );
CREATE POLICY knowledge_manage_admin_manager ON public.knowledge_base_entries
  FOR ALL TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]));

CREATE POLICY whatsapp_read_tenant_staff ON public.whatsapp_channels
  FOR SELECT TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY whatsapp_update_admin_enabled_state ON public.whatsapp_channels
  FOR UPDATE TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[]))
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[]));

CREATE POLICY conversations_read_tenant_or_assignee ON public.conversations
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR (assigned_user_id = auth.uid() AND public.is_tenant_member(tenant_id))
  );
CREATE POLICY conversations_create_staff ON public.conversations
  FOR INSERT TO authenticated
  WITH CHECK (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]));
CREATE POLICY conversations_update_staff_or_assignee ON public.conversations
  FOR UPDATE TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR (assigned_user_id = auth.uid() AND public.is_tenant_member(tenant_id))
  )
  WITH CHECK (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR (assigned_user_id = auth.uid() AND public.is_tenant_member(tenant_id))
  );

CREATE POLICY messages_read_conversation_staff ON public.messages
  FOR SELECT TO authenticated
  USING (
    EXISTS (
      SELECT 1 FROM public.conversations AS c
      WHERE c.tenant_id = messages.tenant_id
        AND c.id = messages.conversation_id
        AND (
          public.has_tenant_role(c.tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
          OR (c.assigned_user_id = auth.uid() AND public.is_tenant_member(c.tenant_id))
        )
    )
  );
CREATE POLICY messages_create_conversation_staff ON public.messages
  FOR INSERT TO authenticated
  WITH CHECK (
    EXISTS (
      SELECT 1 FROM public.conversations AS c
      WHERE c.tenant_id = messages.tenant_id
        AND c.id = messages.conversation_id
        AND public.has_tenant_role(c.tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    )
  );

CREATE POLICY audit_logs_read_tenant_admin_manager_or_platform ON public.audit_logs
  FOR SELECT TO authenticated
  USING (
    (tenant_id IS NOT NULL AND public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER']::public.tenant_role[]))
    OR public.is_platform_staff()
  );
CREATE FUNCTION public.prevent_audit_log_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
  -- Preserve audit rows when the referenced auth user is removed. No other
  -- field or operation may be changed through this exception.
  IF TG_OP = 'UPDATE'
     AND OLD.actor_user_id IS NOT NULL
     AND NEW.actor_user_id IS NULL
     AND (to_jsonb(NEW) - 'actor_user_id') = (to_jsonb(OLD) - 'actor_user_id') THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = '42501';
END;
$$;
CREATE TRIGGER audit_logs_append_only BEFORE UPDATE OR DELETE ON public.audit_logs
  FOR EACH ROW EXECUTE FUNCTION public.prevent_audit_log_mutation();

COMMENT ON COLUMN public.tenants.vertical_type IS
  'Open text identifier for the tenant vertical. PETSHOP is the only enabled product vertical in the MVP.';
COMMENT ON COLUMN public.tenants.enabled_modules IS
  'Tenant module flags. Backend validates module names against its allowlist; MVP remains Pet Shop focused.';
COMMENT ON COLUMN public.appointments.pet_id IS
  'Nullable for shared-schema future vertical compatibility. Backend must require a pet for PETSHOP appointments.';
