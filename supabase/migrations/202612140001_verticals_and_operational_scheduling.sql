-- Add a first explicit second vertical while retaining compatibility with
-- existing tenant rows until operators review any legacy custom values.
ALTER TABLE public.tenants
  ADD CONSTRAINT tenants_vertical_type_supported
  CHECK (vertical_type IN ('PETSHOP', 'BARBEARIA')) NOT VALID;

UPDATE public.tenants
SET enabled_modules = enabled_modules || '{"instagram": false}'::jsonb
WHERE NOT (enabled_modules ? 'instagram');

ALTER TABLE public.tenants
  ALTER COLUMN enabled_modules SET DEFAULT
    '{"pets": true, "pickup_delivery": true, "instagram": false}'::jsonb;

COMMENT ON COLUMN public.tenants.enabled_modules IS
  'Optional tenant features. Core services, customers, appointments and WhatsApp are controlled by vertical and role, not these optional flags.';

-- New Barbershop tenants do not receive pet breed reference data.
CREATE OR REPLACE FUNCTION public.seed_tenant_breeds_after_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF NEW.vertical_type = 'PETSHOP' THEN
    PERFORM public.seed_default_tenant_breeds(NEW.id);
  END IF;
  RETURN NEW;
END;
$$;

-- A conversation can be associated with the pet the customer is discussing.
ALTER TABLE public.conversations
  ADD COLUMN pet_id UUID;

ALTER TABLE public.conversations
  ADD CONSTRAINT conversations_tenant_pet_fk
  FOREIGN KEY (tenant_id, pet_id)
  REFERENCES public.pets (tenant_id, id);

CREATE INDEX conversations_tenant_pet_idx
  ON public.conversations (tenant_id, pet_id)
  WHERE pet_id IS NOT NULL;

-- Pickup and delivery are transport tasks, not appointment services. Keep
-- their two scheduled event timestamps independent of professional capacity.
ALTER TABLE public.pickup_deliveries
  ADD COLUMN planned_pickup_at TIMESTAMPTZ,
  ADD COLUMN planned_delivery_at TIMESTAMPTZ;

UPDATE public.pickup_deliveries AS pd
SET planned_pickup_at = a.starts_at - INTERVAL '20 minutes',
    planned_delivery_at = a.ends_at + INTERVAL '20 minutes'
FROM public.appointments AS a
WHERE a.tenant_id = pd.tenant_id
  AND a.id = pd.appointment_id;

ALTER TABLE public.pickup_deliveries
  ALTER COLUMN planned_pickup_at SET NOT NULL,
  ALTER COLUMN planned_delivery_at SET NOT NULL,
  ADD CONSTRAINT pickup_delivery_event_order
    CHECK (planned_pickup_at < planned_delivery_at);

CREATE INDEX pickup_deliveries_tenant_pickup_at_idx
  ON public.pickup_deliveries (tenant_id, planned_pickup_at);
CREATE INDEX pickup_deliveries_tenant_delivery_at_idx
  ON public.pickup_deliveries (tenant_id, planned_delivery_at);

CREATE OR REPLACE FUNCTION public.set_pickup_delivery_times()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
  appointment_start TIMESTAMPTZ;
  appointment_end TIMESTAMPTZ;
BEGIN
  SELECT starts_at, ends_at
    INTO appointment_start, appointment_end
  FROM public.appointments
  WHERE tenant_id = NEW.tenant_id AND id = NEW.appointment_id;

  IF appointment_start IS NULL OR appointment_end IS NULL THEN
    RAISE EXCEPTION 'appointment not found for pickup schedule' USING ERRCODE = '23503';
  END IF;

  NEW.planned_pickup_at := appointment_start - INTERVAL '20 minutes';
  NEW.planned_delivery_at := appointment_end + INTERVAL '20 minutes';
  RETURN NEW;
END;
$$;

CREATE TRIGGER pickup_deliveries_set_schedule
  BEFORE INSERT OR UPDATE OF tenant_id, appointment_id
  ON public.pickup_deliveries
  FOR EACH ROW EXECUTE FUNCTION public.set_pickup_delivery_times();

CREATE OR REPLACE FUNCTION public.sync_pickup_delivery_times()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
  UPDATE public.pickup_deliveries
  SET planned_pickup_at = NEW.starts_at - INTERVAL '20 minutes',
      planned_delivery_at = NEW.ends_at + INTERVAL '20 minutes'
  WHERE tenant_id = NEW.tenant_id AND appointment_id = NEW.id;
  RETURN NEW;
END;
$$;

CREATE TRIGGER appointments_sync_pickup_delivery_times
  AFTER UPDATE OF starts_at, ends_at
  ON public.appointments
  FOR EACH ROW
  WHEN (OLD.starts_at IS DISTINCT FROM NEW.starts_at OR OLD.ends_at IS DISTINCT FROM NEW.ends_at)
  EXECUTE FUNCTION public.sync_pickup_delivery_times();

-- New bookings made by staff are placed directly on the confirmed schedule.
-- WhatsApp still requires explicit customer confirmation before the insert.
ALTER TABLE public.appointments
  ALTER COLUMN status SET DEFAULT 'CONFIRMED'::public.appointment_status;

-- Tenant rows can only be created by a platform owner who has completed MFA.
-- The initial owner membership is inserted atomically with the tenant.
-- Tenant creation happens through the AAL2 checked SECURITY DEFINER RPC only;
-- direct PostgREST inserts would skip atomic owner membership provisioning.
REVOKE INSERT ON TABLE public.tenants FROM authenticated;

-- Preserve the same MFA boundary when a privileged user calls PostgREST
-- directly instead of going through the FastAPI routes.
DROP POLICY tenants_update_admin ON public.tenants;
CREATE POLICY tenants_update_admin ON public.tenants
  FOR UPDATE TO authenticated
  USING (
    public.has_tenant_role(id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
    AND auth.jwt() ->> 'aal' = 'aal2'
  )
  WITH CHECK (
    public.has_tenant_role(id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
    AND auth.jwt() ->> 'aal' = 'aal2'
  );

DROP POLICY tenants_owner_manage ON public.tenants;
CREATE POLICY tenants_owner_manage ON public.tenants
  FOR ALL TO authenticated
  USING (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2')
  WITH CHECK (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2');

DROP POLICY tenant_memberships_admin_manage ON public.tenant_memberships;
CREATE POLICY tenant_memberships_admin_manage ON public.tenant_memberships
  FOR ALL TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
    AND auth.jwt() ->> 'aal' = 'aal2'
  )
  WITH CHECK (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
    AND auth.jwt() ->> 'aal' = 'aal2'
  );

DROP POLICY tenant_memberships_owner_manage ON public.tenant_memberships;
CREATE POLICY tenant_memberships_owner_manage ON public.tenant_memberships
  FOR ALL TO authenticated
  USING (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2')
  WITH CHECK (public.is_platform_owner() AND auth.jwt() ->> 'aal' = 'aal2');

-- Professionals may update status only on their own assigned appointments.
-- Restrict the grant to the one writable column, then let RLS enforce ownership.
REVOKE UPDATE ON TABLE public.appointments FROM authenticated;
GRANT UPDATE (status) ON TABLE public.appointments TO authenticated;

CREATE POLICY appointments_update_assigned_professional ON public.appointments
  FOR UPDATE TO authenticated
  USING (public.professional_assigned_to_appointment(tenant_id, id))
  WITH CHECK (public.professional_assigned_to_appointment(tenant_id, id));

CREATE OR REPLACE FUNCTION public.create_tenant_for_platform_owner(
  p_name TEXT,
  p_slug TEXT,
  p_vertical_type TEXT,
  p_enabled_modules JSONB,
  p_owner_user_id UUID
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
DECLARE
  created_tenant_id UUID;
BEGIN
  IF NOT public.is_platform_owner() OR auth.jwt() ->> 'aal' IS DISTINCT FROM 'aal2' THEN
    RAISE EXCEPTION 'platform owner with MFA required' USING ERRCODE = '42501';
  END IF;
  IF p_vertical_type NOT IN ('PETSHOP', 'BARBEARIA')
    OR jsonb_typeof(p_enabled_modules) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'invalid tenant configuration' USING ERRCODE = '23514';
  END IF;
  IF EXISTS (
    SELECT 1 FROM jsonb_each(p_enabled_modules) AS module(key, value)
    WHERE module.key NOT IN ('pets', 'pickup_delivery', 'instagram')
       OR jsonb_typeof(module.value) IS DISTINCT FROM 'boolean'
  ) OR (p_vertical_type <> 'PETSHOP' AND (
    COALESCE(p_enabled_modules -> 'pets', 'false'::jsonb) = 'true'::jsonb
    OR COALESCE(p_enabled_modules -> 'pickup_delivery', 'false'::jsonb) = 'true'::jsonb
  )) THEN
    RAISE EXCEPTION 'invalid tenant modules for vertical' USING ERRCODE = '23514';
  END IF;

  INSERT INTO public.tenants (name, slug, vertical_type, enabled_modules)
  VALUES (p_name, p_slug, p_vertical_type, p_enabled_modules)
  RETURNING id INTO created_tenant_id;

  INSERT INTO public.tenant_memberships (tenant_id, user_id, role, is_active)
  VALUES (created_tenant_id, p_owner_user_id, 'TENANT_ADMIN', TRUE);

  RETURN created_tenant_id;
END;
$$;

-- Serialize admin membership removals so two concurrent requests cannot
-- remove the last active tenant administrator at the same time.
CREATE OR REPLACE FUNCTION public.protect_last_active_tenant_admin()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  active_admin_count INTEGER;
BEGIN
  IF OLD.role = 'TENANT_ADMIN' AND OLD.is_active
    AND (TG_OP = 'DELETE' OR NEW.role <> 'TENANT_ADMIN' OR NOT NEW.is_active) THEN
    PERFORM pg_advisory_xact_lock(hashtext(OLD.tenant_id::text), hashtext('last-tenant-admin'));
    SELECT count(*) INTO active_admin_count
    FROM public.tenant_memberships
    WHERE tenant_id = OLD.tenant_id
      AND role = 'TENANT_ADMIN'
      AND is_active
      AND user_id <> OLD.user_id;
    IF active_admin_count = 0 THEN
      RAISE EXCEPTION 'tenant must retain an active administrator' USING ERRCODE = '23514';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER tenant_memberships_preserve_active_admin
  BEFORE UPDATE OF role, is_active OR DELETE ON public.tenant_memberships
  FOR EACH ROW EXECUTE FUNCTION public.protect_last_active_tenant_admin();

REVOKE ALL ON FUNCTION public.create_tenant_for_platform_owner(TEXT, TEXT, TEXT, JSONB, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.create_tenant_for_platform_owner(TEXT, TEXT, TEXT, JSONB, UUID) TO authenticated;

-- Update the appointment invariant: pet_id is required only when the Pet Shop
-- pet module is enabled. Barbearia and pet-disabled tenants remain petless.
CREATE OR REPLACE FUNCTION public.create_appointment_if_available(
  p_tenant_id UUID,
  p_customer_id UUID,
  p_pet_id UUID,
  p_service_id UUID,
  p_professional_id UUID,
  p_starts_at TIMESTAMPTZ,
  p_ends_at TIMESTAMPTZ,
  p_requires_pickup BOOLEAN,
  p_notes TEXT,
  p_pickup_address TEXT,
  p_pickup_notes TEXT,
  p_source TEXT DEFAULT 'MANUAL'
)
RETURNS SETOF public.appointments
LANGUAGE plpgsql
SET search_path = pg_catalog, public, auth
AS $$
DECLARE
  created public.appointments;
  tenant_timezone TEXT;
  tenant_vertical TEXT;
  tenant_modules JSONB;
  unassigned_capacity SMALLINT;
  active_unassigned_count INTEGER;
  service_duration INTEGER;
  selected_pet_size TEXT := 'ALL';
  selected_breed_id UUID;
  breed_default_size TEXT;
  variant_duration INTEGER;
  variant_active BOOLEAN;
  local_start TIMESTAMP;
  local_end TIMESTAMP;
  business_day public.tenant_business_hours;
  trusted_system_call BOOLEAN := current_setting('request.jwt.claim.role', true) = 'service_role';
BEGIN
  IF p_source IS NULL OR p_source NOT IN ('MANUAL', 'WHATSAPP_AI') THEN
    RAISE EXCEPTION 'invalid appointment source' USING ERRCODE = '23514';
  END IF;
  IF NOT trusted_system_call AND NOT public.has_tenant_role(
    p_tenant_id,
    ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]
  ) THEN
    RAISE EXCEPTION 'appointment access denied' USING ERRCODE = '42501';
  END IF;

  SELECT timezone, vertical_type, enabled_modules, max_concurrent_appointments
    INTO tenant_timezone, tenant_vertical, tenant_modules, unassigned_capacity
    FROM public.tenants WHERE id = p_tenant_id AND is_active;
  SELECT duration_minutes INTO service_duration FROM public.services
    WHERE tenant_id = p_tenant_id AND id = p_service_id AND is_active;
  IF tenant_timezone IS NULL OR service_duration IS NULL THEN
    RAISE EXCEPTION 'tenant or service unavailable' USING ERRCODE = '23503';
  END IF;
  IF tenant_vertical = 'PETSHOP' AND COALESCE(tenant_modules -> 'pets', 'false'::jsonb) = 'true'::jsonb AND p_pet_id IS NULL THEN
    RAISE EXCEPTION 'pet required for enabled Pet Shop pet module' USING ERRCODE = '23514';
  END IF;
  IF p_pet_id IS NOT NULL AND (tenant_vertical <> 'PETSHOP' OR COALESCE(tenant_modules -> 'pets', 'false'::jsonb) <> 'true'::jsonb) THEN
    RAISE EXCEPTION 'pet module is not enabled for this tenant' USING ERRCODE = '23514';
  END IF;
  IF p_pet_id IS NOT NULL THEN
    SELECT size, breed_id INTO selected_pet_size, selected_breed_id
    FROM public.pets WHERE tenant_id = p_tenant_id AND id = p_pet_id;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'pet unavailable' USING ERRCODE = '23503';
    END IF;
    IF selected_breed_id IS NOT NULL THEN
      SELECT default_size INTO breed_default_size FROM public.tenant_breeds
      WHERE tenant_id = p_tenant_id AND id = selected_breed_id AND is_active;
      IF NOT FOUND THEN
        RAISE EXCEPTION 'breed unavailable' USING ERRCODE = '23503';
      END IF;
      IF selected_pet_size IS NULL THEN
        selected_pet_size := breed_default_size;
      END IF;
    END IF;
    selected_pet_size := COALESCE(selected_pet_size, 'ALL');
  END IF;
  SELECT duration_minutes, is_active INTO variant_duration, variant_active
  FROM public.service_variants
  WHERE tenant_id = p_tenant_id AND service_id = p_service_id
    AND pet_size IN (selected_pet_size, 'ALL')
  ORDER BY (pet_size = selected_pet_size) DESC
  LIMIT 1;
  IF FOUND THEN
    IF NOT variant_active THEN
      RAISE EXCEPTION 'service unavailable for pet size' USING ERRCODE = '23514';
    END IF;
    service_duration := variant_duration;
  END IF;
  IF selected_breed_id IS NOT NULL THEN
    SELECT custom_duration_minutes INTO variant_duration
    FROM public.breed_service_rules
    WHERE tenant_id = p_tenant_id AND breed_id = selected_breed_id AND service_id = p_service_id;
    IF FOUND AND variant_duration IS NOT NULL THEN
      service_duration := variant_duration;
    END IF;
  END IF;
  IF p_professional_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.professionals WHERE tenant_id = p_tenant_id
      AND id = p_professional_id AND is_active
  ) THEN
    RAISE EXCEPTION 'professional unavailable' USING ERRCODE = '23503';
  END IF;
  IF p_ends_at <= p_starts_at OR p_ends_at - p_starts_at <> make_interval(mins => service_duration) THEN
    RAISE EXCEPTION 'appointment duration mismatch' USING ERRCODE = '23514';
  END IF;
  IF p_requires_pickup AND (
    COALESCE(tenant_modules -> 'pickup_delivery', 'false'::jsonb) <> 'true'::jsonb
    OR p_pickup_address IS NULL OR length(btrim(p_pickup_address)) = 0
  ) THEN
    RAISE EXCEPTION 'pickup unavailable or missing address' USING ERRCODE = '23514';
  END IF;

  local_start := p_starts_at AT TIME ZONE tenant_timezone;
  local_end := p_ends_at AT TIME ZONE tenant_timezone;
  SELECT * INTO business_day FROM public.tenant_business_hours
    WHERE tenant_id = p_tenant_id AND weekday = EXTRACT(DOW FROM local_start)::SMALLINT;
  IF business_day.id IS NULL OR business_day.is_closed OR local_start::DATE <> local_end::DATE
    OR local_start::TIME < business_day.opens_at OR local_end::TIME > business_day.closes_at THEN
    RAISE EXCEPTION 'outside business hours' USING ERRCODE = '23514';
  END IF;

  IF p_professional_id IS NULL THEN
    PERFORM pg_advisory_xact_lock(hashtext(p_tenant_id::text), 0);
    SELECT count(*) INTO active_unassigned_count FROM public.appointments AS a
    WHERE a.tenant_id = p_tenant_id AND a.professional_id IS NULL
      AND a.status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
      AND tstzrange(a.starts_at, a.ends_at, '[)') && tstzrange(p_starts_at, p_ends_at, '[)');
    IF active_unassigned_count >= unassigned_capacity THEN
      RAISE EXCEPTION 'unassigned appointment capacity reached' USING ERRCODE = '23P01';
    END IF;
  ELSIF EXISTS (
    SELECT 1 FROM public.appointments AS a
    WHERE a.tenant_id = p_tenant_id AND a.professional_id = p_professional_id
      AND a.status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
      AND tstzrange(a.starts_at, a.ends_at, '[)') && tstzrange(p_starts_at, p_ends_at, '[)')
  ) THEN
    RAISE EXCEPTION 'appointment slot unavailable' USING ERRCODE = '23P01';
  END IF;

  INSERT INTO public.appointments (
    tenant_id, customer_id, pet_id, service_id, professional_id,
    starts_at, ends_at, requires_pickup, notes, source
  ) VALUES (
    p_tenant_id, p_customer_id, p_pet_id, p_service_id, p_professional_id,
    p_starts_at, p_ends_at, p_requires_pickup, p_notes, p_source
  ) RETURNING * INTO created;

  IF p_requires_pickup THEN
    INSERT INTO public.pickup_deliveries (tenant_id, appointment_id, address_line, notes)
    VALUES (p_tenant_id, created.id, p_pickup_address, p_pickup_notes);
  END IF;
  RETURN NEXT created;
END;
$$;

REVOKE ALL ON FUNCTION public.create_appointment_if_available(
  UUID, UUID, UUID, UUID, UUID, TIMESTAMPTZ, TIMESTAMPTZ, BOOLEAN, TEXT, TEXT, TEXT, TEXT
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.create_appointment_if_available(
  UUID, UUID, UUID, UUID, UUID, TIMESTAMPTZ, TIMESTAMPTZ, BOOLEAN, TEXT, TEXT, TEXT, TEXT
) TO authenticated, service_role;

COMMENT ON COLUMN public.pickup_deliveries.planned_pickup_at IS
  'Separate transport task scheduled 20 minutes before the appointment; does not reserve professional capacity.';
COMMENT ON COLUMN public.pickup_deliveries.planned_delivery_at IS
  'Separate transport task scheduled 20 minutes after the appointment; does not reserve professional capacity.';
COMMENT ON COLUMN public.tenant_business_hours.weekday IS
  'PostgreSQL DOW convention: Sunday=0, Monday=1, ..., Saturday=6.';
