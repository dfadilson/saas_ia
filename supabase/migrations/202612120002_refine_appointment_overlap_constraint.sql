-- Migration 202612120001 has already been applied in Supabase Cloud. Refine
-- its constraint in place so inactive appointments and unassigned bookings
-- are excluded from the per-professional overlap rule.
ALTER TABLE public.appointments
  DROP CONSTRAINT IF EXISTS appointments_professional_required;
ALTER TABLE public.appointments
  DROP CONSTRAINT IF EXISTS appointments_no_professional_overlap;
ALTER TABLE public.appointments
  ADD CONSTRAINT appointments_no_professional_overlap
  EXCLUDE USING gist (
    tenant_id extensions.gist_uuid_ops WITH =,
    professional_id extensions.gist_uuid_ops WITH =,
    tstzrange(starts_at, ends_at, '[)') WITH &&
  ) WHERE (
    professional_id IS NOT NULL
    AND status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
  );

-- Unassigned appointments use a tenant-level capacity. Existing tenants start
-- conservatively at one concurrent unassigned booking; the backend reads this
-- value when deriving availability and enforcing reservation capacity.
ALTER TABLE public.tenants
  ADD COLUMN IF NOT EXISTS max_concurrent_appointments SMALLINT NOT NULL DEFAULT 1
  CHECK (max_concurrent_appointments BETWEEN 1 AND 100);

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
  p_pickup_notes TEXT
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
  local_start TIMESTAMP;
  local_end TIMESTAMP;
  business_day public.tenant_business_hours;
BEGIN
  IF NOT public.has_tenant_role(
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
  IF tenant_vertical = 'PETSHOP' AND p_pet_id IS NULL THEN
    RAISE EXCEPTION 'pet required for PETSHOP' USING ERRCODE = '23514';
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
    -- Serialize unassigned reservations for this tenant, then enforce the
    -- configured concurrent capacity against half-open time ranges.
    PERFORM pg_advisory_xact_lock(hashtext(p_tenant_id::text), 0);
    SELECT count(*) INTO active_unassigned_count FROM public.appointments AS a
    WHERE a.tenant_id = p_tenant_id
      AND a.professional_id IS NULL
      AND a.status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
      AND tstzrange(a.starts_at, a.ends_at, '[)') && tstzrange(p_starts_at, p_ends_at, '[)');
    IF active_unassigned_count >= unassigned_capacity THEN
      RAISE EXCEPTION 'unassigned appointment capacity reached' USING ERRCODE = '23P01';
    END IF;
  ELSIF EXISTS (
    SELECT 1 FROM public.appointments AS a
    WHERE a.tenant_id = p_tenant_id
      AND a.professional_id = p_professional_id
      AND a.status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
      AND tstzrange(a.starts_at, a.ends_at, '[)') && tstzrange(p_starts_at, p_ends_at, '[)')
  ) THEN
    RAISE EXCEPTION 'appointment slot unavailable' USING ERRCODE = '23P01';
  END IF;

  INSERT INTO public.appointments (
    tenant_id, customer_id, pet_id, service_id, professional_id,
    starts_at, ends_at, requires_pickup, notes
  ) VALUES (
    p_tenant_id, p_customer_id, p_pet_id, p_service_id, p_professional_id,
    p_starts_at, p_ends_at, p_requires_pickup, p_notes
  ) RETURNING * INTO created;
  IF p_requires_pickup THEN
    INSERT INTO public.pickup_deliveries (tenant_id, appointment_id, address_line, notes)
    VALUES (p_tenant_id, created.id, p_pickup_address, p_pickup_notes);
  END IF;
  RETURN NEXT created;
END;
$$;
