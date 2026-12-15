-- Bloco G: leva e traz has its own agenda, limited by the number of active drivers.
-- A pickup row yields two stops (busca = planned_pickup_at, entrega = planned_delivery_at).
-- Each stop occupies one driver for 20 minutes. Tenants without a registered driver
-- are treated as having one unnamed driver so existing operations keep working.

CREATE OR REPLACE FUNCTION public.pickup_stop_overlap_count(
  p_tenant_id UUID,
  p_from TIMESTAMPTZ,
  p_exclude_appointment UUID DEFAULT NULL
)
RETURNS INTEGER
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  SELECT count(*)::INTEGER
  FROM (
    SELECT pd.planned_pickup_at AS stop_at
      FROM public.pickup_deliveries AS pd
      WHERE pd.tenant_id = p_tenant_id
        AND pd.status NOT IN ('CANCELED', 'DELIVERED')
        AND pd.appointment_id IS DISTINCT FROM p_exclude_appointment
    UNION ALL
    SELECT pd.planned_delivery_at
      FROM public.pickup_deliveries AS pd
      WHERE pd.tenant_id = p_tenant_id
        AND pd.status NOT IN ('CANCELED', 'DELIVERED')
        AND pd.appointment_id IS DISTINCT FROM p_exclude_appointment
  ) AS stops
  WHERE tstzrange(stops.stop_at, stops.stop_at + INTERVAL '20 minutes', '[)')
        && tstzrange(p_from, p_from + INTERVAL '20 minutes', '[)');
$$;
REVOKE ALL ON FUNCTION public.pickup_stop_overlap_count(UUID, TIMESTAMPTZ, UUID) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.enforce_pickup_driver_capacity()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  driver_count INTEGER;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), 1);
  SELECT GREATEST(count(*), 1)::INTEGER INTO driver_count
    FROM public.tenant_memberships
    WHERE tenant_id = NEW.tenant_id AND role = 'DRIVER' AND is_active;
  IF public.pickup_stop_overlap_count(NEW.tenant_id, NEW.planned_pickup_at, NEW.appointment_id) >= driver_count
     OR public.pickup_stop_overlap_count(NEW.tenant_id, NEW.planned_delivery_at, NEW.appointment_id) >= driver_count THEN
    RAISE EXCEPTION 'pickup driver capacity reached' USING ERRCODE = '23P01';
  END IF;
  RETURN NEW;
END;
$$;

-- Runs after pickup_deliveries_set_schedule (alphabetical order) so planned times are already set.
DROP TRIGGER IF EXISTS pickup_deliveries_validate_driver_capacity ON public.pickup_deliveries;
CREATE TRIGGER pickup_deliveries_validate_driver_capacity
  BEFORE INSERT ON public.pickup_deliveries
  FOR EACH ROW EXECUTE FUNCTION public.enforce_pickup_driver_capacity();

GRANT SELECT ON TABLE public.pickup_deliveries, public.tenant_memberships TO service_role;

-- Adds leva e traz to an appointment that already exists, so the AI never has to
-- create a second appointment just to include pickup.
CREATE OR REPLACE FUNCTION public.add_pickup_to_appointment(
  p_tenant_id UUID,
  p_appointment_id UUID,
  p_customer_id UUID,
  p_pickup_address TEXT,
  p_pickup_notes TEXT DEFAULT NULL
)
RETURNS SETOF public.pickup_deliveries
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
DECLARE
  appt public.appointments;
  tenant_modules JSONB;
  created public.pickup_deliveries;
  trusted_system_call BOOLEAN := current_setting('request.jwt.claim.role', true) = 'service_role';
BEGIN
  IF NOT trusted_system_call AND NOT public.has_tenant_role(
    p_tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[]
  ) THEN
    RAISE EXCEPTION 'appointment access denied' USING ERRCODE = '42501';
  END IF;
  SELECT enabled_modules INTO tenant_modules FROM public.tenants WHERE id = p_tenant_id AND is_active;
  IF tenant_modules IS NULL OR COALESCE(tenant_modules -> 'pickup_delivery', 'false'::jsonb) <> 'true'::jsonb THEN
    RAISE EXCEPTION 'pickup unavailable' USING ERRCODE = '23514';
  END IF;
  IF p_pickup_address IS NULL OR length(btrim(p_pickup_address)) < 5 THEN
    RAISE EXCEPTION 'pickup address missing' USING ERRCODE = '23514';
  END IF;
  SELECT * INTO appt FROM public.appointments
    WHERE tenant_id = p_tenant_id AND id = p_appointment_id AND customer_id = p_customer_id
    FOR UPDATE;
  IF NOT FOUND OR appt.status NOT IN ('PENDING_CONFIRMATION', 'CONFIRMED') OR appt.starts_at <= now() THEN
    RAISE EXCEPTION 'appointment unavailable for pickup' USING ERRCODE = '23503';
  END IF;
  IF appt.requires_pickup OR EXISTS (
    SELECT 1 FROM public.pickup_deliveries WHERE tenant_id = p_tenant_id AND appointment_id = p_appointment_id
  ) THEN
    RAISE EXCEPTION 'appointment already has pickup' USING ERRCODE = '23505';
  END IF;

  INSERT INTO public.pickup_deliveries (tenant_id, appointment_id, address_line, notes)
  VALUES (p_tenant_id, p_appointment_id, btrim(p_pickup_address), p_pickup_notes)
  RETURNING * INTO created;
  UPDATE public.appointments SET requires_pickup = TRUE WHERE tenant_id = p_tenant_id AND id = p_appointment_id;
  RETURN NEXT created;
END;
$$;
REVOKE ALL ON FUNCTION public.add_pickup_to_appointment(UUID, UUID, UUID, TEXT, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.add_pickup_to_appointment(UUID, UUID, UUID, TEXT, TEXT) TO authenticated, service_role;
