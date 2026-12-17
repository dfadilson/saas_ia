-- Bloco S: viagem compartilhada no leva e traz.
-- Quando o estabelecimento ativa pickup_group_together, os pets do MESMO pedido (create_appointment_group)
-- são buscados e entregues juntos: uma busca 20 min antes do primeiro atendimento e uma entrega 20 min depois
-- do último. As linhas de pickup_deliveries do pedido compartilham trip_group_id, ocupam UMA parada de
-- motorista e têm os mesmos horários planejados.
-- Ordem: rodar depois de 202612160003 e 202612160004.

ALTER TABLE public.tenants
  ADD COLUMN IF NOT EXISTS pickup_group_together BOOLEAN NOT NULL DEFAULT FALSE;

GRANT UPDATE (pickup_group_together) ON public.tenants TO service_role;

COMMENT ON COLUMN public.tenants.pickup_group_together IS
  'TRUE = pets do mesmo pedido são buscados e entregues juntos em uma só viagem (uma parada de motorista, preço cobrado uma vez).';

ALTER TABLE public.pickup_deliveries
  ADD COLUMN IF NOT EXISTS trip_group_id UUID;

CREATE INDEX IF NOT EXISTS pickup_deliveries_tenant_trip_group_idx
  ON public.pickup_deliveries (tenant_id, trip_group_id)
  WHERE trip_group_id IS NOT NULL;

COMMENT ON COLUMN public.pickup_deliveries.trip_group_id IS
  'Linhas com o mesmo valor são uma única viagem (mesmos horários e motorista); NULL = viagem individual.';

-- The shared trip id travels to the insert trigger like the leg does: a transaction-local setting.
CREATE OR REPLACE FUNCTION public.apply_pickup_leg_setting()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
  requested TEXT := nullif(current_setting('app.pickup_leg', true), '');
  requested_trip TEXT := nullif(current_setting('app.pickup_trip_group', true), '');
BEGIN
  IF requested IS NOT NULL THEN
    NEW.leg := requested;
  END IF;
  IF requested_trip IS NOT NULL THEN
    NEW.trip_group_id := requested_trip::UUID;
  END IF;
  RETURN NEW;
END;
$$;

-- One stop per trip: rows of the same trip count once. A group can be left out (its own members while it is being created).
DROP FUNCTION IF EXISTS public.pickup_stop_overlap_count(UUID, TIMESTAMPTZ, UUID);

CREATE FUNCTION public.pickup_stop_overlap_count(
  p_tenant_id UUID,
  p_from TIMESTAMPTZ,
  p_exclude_appointment UUID DEFAULT NULL,
  p_exclude_trip UUID DEFAULT NULL
)
RETURNS INTEGER
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  SELECT count(DISTINCT stops.trip_key)::INTEGER
  FROM (
    SELECT pd.planned_pickup_at AS stop_at, COALESCE(pd.trip_group_id, pd.id) AS trip_key
      FROM public.pickup_deliveries AS pd
      WHERE pd.tenant_id = p_tenant_id
        AND pd.status NOT IN ('CANCELED', 'DELIVERED')
        AND pd.leg IN ('BOTH', 'PICKUP_ONLY')
        AND pd.appointment_id IS DISTINCT FROM p_exclude_appointment
        AND pd.trip_group_id IS DISTINCT FROM p_exclude_trip
    UNION ALL
    SELECT pd.planned_delivery_at, COALESCE(pd.trip_group_id, pd.id)
      FROM public.pickup_deliveries AS pd
      WHERE pd.tenant_id = p_tenant_id
        AND pd.status NOT IN ('CANCELED', 'DELIVERED')
        AND pd.leg IN ('BOTH', 'DELIVERY_ONLY')
        AND pd.appointment_id IS DISTINCT FROM p_exclude_appointment
        AND pd.trip_group_id IS DISTINCT FROM p_exclude_trip
  ) AS stops
  WHERE tstzrange(stops.stop_at, stops.stop_at + INTERVAL '20 minutes', '[)')
        && tstzrange(p_from, p_from + INTERVAL '20 minutes', '[)');
$$;
REVOKE ALL ON FUNCTION public.pickup_stop_overlap_count(UUID, TIMESTAMPTZ, UUID, UUID) FROM PUBLIC, anon, authenticated;

-- A row that belongs to a trip is validated against OTHER trips only; the whole trip is validated once,
-- with its final times, by assert_pickup_trip_capacity (called by create_appointment_group).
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
  IF NEW.trip_group_id IS NOT NULL THEN
    RETURN NEW;
  END IF;
  IF (NEW.leg IN ('BOTH', 'PICKUP_ONLY')
        AND public.pickup_stop_overlap_count(NEW.tenant_id, NEW.planned_pickup_at, NEW.appointment_id, NULL) >= driver_count)
     OR (NEW.leg IN ('BOTH', 'DELIVERY_ONLY')
        AND public.pickup_stop_overlap_count(NEW.tenant_id, NEW.planned_delivery_at, NEW.appointment_id, NULL) >= driver_count) THEN
    RAISE EXCEPTION 'pickup driver capacity reached' USING ERRCODE = '23P01';
  END IF;
  RETURN NEW;
END;
$$;

-- Recomputes the shared times of a trip from its (not canceled) appointments: pickup = earliest start - 20 min,
-- delivery = latest end + 20 min.
CREATE OR REPLACE FUNCTION public.refresh_pickup_trip(p_tenant_id UUID, p_trip_group_id UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  first_start TIMESTAMPTZ;
  last_end TIMESTAMPTZ;
BEGIN
  SELECT min(a.starts_at), max(a.ends_at) INTO first_start, last_end
    FROM public.pickup_deliveries AS pd
    JOIN public.appointments AS a ON a.tenant_id = pd.tenant_id AND a.id = pd.appointment_id
    WHERE pd.tenant_id = p_tenant_id AND pd.trip_group_id = p_trip_group_id AND pd.status <> 'CANCELED';
  IF first_start IS NULL THEN
    RETURN;
  END IF;
  UPDATE public.pickup_deliveries
    SET planned_pickup_at = first_start - INTERVAL '20 minutes',
        planned_delivery_at = last_end + INTERVAL '20 minutes'
    WHERE tenant_id = p_tenant_id AND trip_group_id = p_trip_group_id
      AND (planned_pickup_at IS DISTINCT FROM first_start - INTERVAL '20 minutes'
           OR planned_delivery_at IS DISTINCT FROM last_end + INTERVAL '20 minutes');
END;
$$;
REVOKE ALL ON FUNCTION public.refresh_pickup_trip(UUID, UUID) FROM PUBLIC, anon, authenticated;

-- Raises 23P01 when the trip (with its final shared times) does not fit the drivers, counting other trips only.
CREATE OR REPLACE FUNCTION public.assert_pickup_trip_capacity(p_tenant_id UUID, p_trip_group_id UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  trip RECORD;
  driver_count INTEGER;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext(p_tenant_id::text), 1);
  SELECT GREATEST(count(*), 1)::INTEGER INTO driver_count
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND role = 'DRIVER' AND is_active;
  SELECT planned_pickup_at, planned_delivery_at, leg INTO trip
    FROM public.pickup_deliveries
    WHERE tenant_id = p_tenant_id AND trip_group_id = p_trip_group_id
    LIMIT 1;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  IF (trip.leg IN ('BOTH', 'PICKUP_ONLY')
        AND public.pickup_stop_overlap_count(p_tenant_id, trip.planned_pickup_at, NULL, p_trip_group_id) >= driver_count)
     OR (trip.leg IN ('BOTH', 'DELIVERY_ONLY')
        AND public.pickup_stop_overlap_count(p_tenant_id, trip.planned_delivery_at, NULL, p_trip_group_id) >= driver_count) THEN
    RAISE EXCEPTION 'pickup driver capacity reached' USING ERRCODE = '23P01';
  END IF;
END;
$$;
REVOKE ALL ON FUNCTION public.assert_pickup_trip_capacity(UUID, UUID) FROM PUBLIC, anon, authenticated;

-- A pet whose appointment is moved leaves the shared trip (it gets its own times); the pets that stay are re-timed.
CREATE OR REPLACE FUNCTION public.sync_pickup_delivery_times()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
  previous_trip UUID;
BEGIN
  SELECT trip_group_id INTO previous_trip
    FROM public.pickup_deliveries
    WHERE tenant_id = NEW.tenant_id AND appointment_id = NEW.id;
  UPDATE public.pickup_deliveries
  SET planned_pickup_at = NEW.starts_at - INTERVAL '20 minutes',
      planned_delivery_at = NEW.ends_at + INTERVAL '20 minutes',
      trip_group_id = NULL
  WHERE tenant_id = NEW.tenant_id AND appointment_id = NEW.id;
  IF previous_trip IS NOT NULL THEN
    PERFORM public.refresh_pickup_trip(NEW.tenant_id, previous_trip);
  END IF;
  RETURN NEW;
END;
$$;

-- When a pet of a trip is canceled or its leva e traz removed, the others are re-timed.
CREATE OR REPLACE FUNCTION public.refresh_trip_after_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF OLD.trip_group_id IS NOT NULL THEN
    PERFORM public.refresh_pickup_trip(OLD.tenant_id, OLD.trip_group_id);
  END IF;
  RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS pickup_deliveries_refresh_trip_status ON public.pickup_deliveries;
CREATE TRIGGER pickup_deliveries_refresh_trip_status
  AFTER UPDATE OF status ON public.pickup_deliveries
  FOR EACH ROW
  WHEN (OLD.trip_group_id IS NOT NULL AND NEW.status = 'CANCELED' AND OLD.status IS DISTINCT FROM NEW.status)
  EXECUTE FUNCTION public.refresh_trip_after_change();

DROP TRIGGER IF EXISTS pickup_deliveries_refresh_trip_delete ON public.pickup_deliveries;
CREATE TRIGGER pickup_deliveries_refresh_trip_delete
  AFTER DELETE ON public.pickup_deliveries
  FOR EACH ROW
  WHEN (OLD.trip_group_id IS NOT NULL)
  EXECUTE FUNCTION public.refresh_trip_after_change();

-- create_appointment_group: with pickup_group_together the pets of the order share one trip.
CREATE OR REPLACE FUNCTION public.create_appointment_group(
  p_tenant_id UUID,
  p_customer_id UUID,
  p_items JSONB,
  p_requires_pickup BOOLEAN DEFAULT FALSE,
  p_pickup_address TEXT DEFAULT NULL,
  p_pickup_notes TEXT DEFAULT NULL,
  p_pickup_leg TEXT DEFAULT 'BOTH',
  p_source TEXT DEFAULT 'MANUAL'
)
RETURNS SETOF public.appointments
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
  item JSONB;
  created public.appointments;
  new_group_id UUID := gen_random_uuid();
  shared_trip BOOLEAN := FALSE;
BEGIN
  IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array'
     OR jsonb_array_length(p_items) < 2 OR jsonb_array_length(p_items) > 4 THEN
    RAISE EXCEPTION 'invalid appointment group' USING ERRCODE = '23514';
  END IF;
  IF p_pickup_leg IS NULL OR p_pickup_leg NOT IN ('BOTH', 'PICKUP_ONLY', 'DELIVERY_ONLY') THEN
    RAISE EXCEPTION 'invalid pickup leg' USING ERRCODE = '23514';
  END IF;
  IF p_requires_pickup THEN
    SELECT COALESCE(pickup_group_together, FALSE) INTO shared_trip FROM public.tenants WHERE id = p_tenant_id;
    shared_trip := COALESCE(shared_trip, FALSE);
  END IF;
  PERFORM set_config('app.pickup_leg', p_pickup_leg, true);
  IF shared_trip THEN
    PERFORM set_config('app.pickup_trip_group', new_group_id::text, true);
  END IF;
  FOR item IN
    SELECT element.value FROM jsonb_array_elements(p_items) WITH ORDINALITY AS element(value, position)
    ORDER BY element.position
  LOOP
    SELECT * INTO created FROM public.create_appointment_if_available(
      p_tenant_id,
      p_customer_id,
      NULLIF(item ->> 'pet_id', '')::UUID,
      (item ->> 'service_id')::UUID,
      NULLIF(item ->> 'professional_id', '')::UUID,
      (item ->> 'starts_at')::TIMESTAMPTZ,
      (item ->> 'ends_at')::TIMESTAMPTZ,
      p_requires_pickup,
      NULLIF(item ->> 'notes', ''),
      p_pickup_address,
      p_pickup_notes,
      p_source
    );
    UPDATE public.appointments SET booking_group_id = new_group_id
      WHERE tenant_id = p_tenant_id AND id = created.id
      RETURNING * INTO created;
    RETURN NEXT created;
  END LOOP;
  IF shared_trip THEN
    PERFORM public.refresh_pickup_trip(p_tenant_id, new_group_id);
    PERFORM public.assert_pickup_trip_capacity(p_tenant_id, new_group_id);
    PERFORM set_config('app.pickup_trip_group', '', true);
  END IF;
  PERFORM set_config('app.pickup_leg', '', true);
END;
$$;

REVOKE ALL ON FUNCTION public.create_appointment_group(UUID, UUID, JSONB, BOOLEAN, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_appointment_group(UUID, UUID, JSONB, BOOLEAN, TEXT, TEXT, TEXT, TEXT) TO authenticated, service_role;
