-- Bloco I: enforce the tenant's interval between clients at the database level.
-- A booking from 14h to 15h with a 10 minute interval only lets the same professional
-- take the next client from 15h10. Applies to every insert path (AI, staff, API).

CREATE OR REPLACE FUNCTION public.appointments_enforce_buffer()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
  gap_minutes INTEGER;
  capacity SMALLINT;
  window_range TSTZRANGE;
  clashes INTEGER;
BEGIN
  IF NEW.status NOT IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS') THEN
    RETURN NEW;
  END IF;

  SELECT appointment_buffer_minutes, max_concurrent_appointments
    INTO gap_minutes, capacity
    FROM public.tenants WHERE id = NEW.tenant_id;
  gap_minutes := COALESCE(gap_minutes, 0);
  IF gap_minutes = 0 THEN
    RETURN NEW;
  END IF;

  window_range := tstzrange(
    NEW.starts_at - make_interval(mins => gap_minutes),
    NEW.ends_at + make_interval(mins => gap_minutes),
    '[)'
  );

  IF NEW.professional_id IS NOT NULL THEN
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.professional_id::text));
    SELECT count(*) INTO clashes FROM public.appointments AS a
    WHERE a.tenant_id = NEW.tenant_id
      AND a.professional_id = NEW.professional_id
      AND a.id <> NEW.id
      AND a.status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
      AND tstzrange(a.starts_at, a.ends_at, '[)') && window_range;
    IF clashes > 0 THEN
      RAISE EXCEPTION 'appointment interval between clients not respected' USING ERRCODE = '23P01';
    END IF;
  ELSE
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), 0);
    SELECT count(*) INTO clashes FROM public.appointments AS a
    WHERE a.tenant_id = NEW.tenant_id
      AND a.professional_id IS NULL
      AND a.id <> NEW.id
      AND a.status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
      AND tstzrange(a.starts_at, a.ends_at, '[)') && window_range;
    IF clashes >= GREATEST(COALESCE(capacity, 1), 1) THEN
      RAISE EXCEPTION 'appointment interval between clients not respected' USING ERRCODE = '23P01';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS appointments_enforce_buffer ON public.appointments;
CREATE TRIGGER appointments_enforce_buffer
  BEFORE INSERT OR UPDATE OF starts_at, ends_at, professional_id ON public.appointments
  FOR EACH ROW EXECUTE FUNCTION public.appointments_enforce_buffer();

COMMENT ON FUNCTION public.appointments_enforce_buffer() IS
  'Rejects bookings closer than tenants.appointment_buffer_minutes to another active booking of the same professional (or of the shared unassigned capacity).';
