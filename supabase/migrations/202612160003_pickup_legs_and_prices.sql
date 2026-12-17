-- Bloco Q: leva e traz por trecho e com preço configurável.
--
-- Trechos (pickup_deliveries.leg):
--   BOTH          nós buscamos e entregamos o pet (comportamento antigo; padrão)
--   PICKUP_ONLY   só busca: nós buscamos, o cliente retira o pet no estabelecimento
--   DELIVERY_ONLY só entrega: o cliente traz o pet, nós entregamos depois do serviço
-- planned_pickup_at / planned_delivery_at continuam sempre preenchidos (a tela e as ordenações
-- dependem deles); a reserva de motorista passa a contar apenas os trechos realmente usados.
--
-- Preços por estabelecimento (centavos; NULL ou 0 = sem custo): só busca, só entrega e os dois.

ALTER TABLE public.pickup_deliveries
  ADD COLUMN IF NOT EXISTS leg TEXT NOT NULL DEFAULT 'BOTH'
    CONSTRAINT pickup_deliveries_leg_check CHECK (leg IN ('BOTH', 'PICKUP_ONLY', 'DELIVERY_ONLY'));

COMMENT ON COLUMN public.pickup_deliveries.leg IS
  'BOTH = busca e entrega; PICKUP_ONLY = só busca; DELIVERY_ONLY = só entrega. Só os trechos usados ocupam motorista.';

ALTER TABLE public.tenants
  ADD COLUMN IF NOT EXISTS pickup_price_cents INTEGER
    CHECK (pickup_price_cents IS NULL OR pickup_price_cents BETWEEN 0 AND 100000000),
  ADD COLUMN IF NOT EXISTS delivery_price_cents INTEGER
    CHECK (delivery_price_cents IS NULL OR delivery_price_cents BETWEEN 0 AND 100000000),
  ADD COLUMN IF NOT EXISTS pickup_delivery_price_cents INTEGER
    CHECK (pickup_delivery_price_cents IS NULL OR pickup_delivery_price_cents BETWEEN 0 AND 100000000);

GRANT UPDATE (pickup_price_cents, delivery_price_cents, pickup_delivery_price_cents) ON public.tenants TO service_role;

COMMENT ON COLUMN public.tenants.pickup_price_cents IS 'Preço do leva e traz só com busca (centavos). NULL/0 = sem custo.';
COMMENT ON COLUMN public.tenants.delivery_price_cents IS 'Preço do leva e traz só com entrega (centavos). NULL/0 = sem custo.';
COMMENT ON COLUMN public.tenants.pickup_delivery_price_cents IS 'Preço do leva e traz com busca e entrega (centavos). NULL/0 = sem custo.';

-- The leg chosen by create_appointment_with_pickup_leg travels to the insert trigger through a
-- transaction-local setting, so the (large) booking function keeps validating everything unchanged.
CREATE OR REPLACE FUNCTION public.apply_pickup_leg_setting()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
  requested TEXT := nullif(current_setting('app.pickup_leg', true), '');
BEGIN
  IF requested IS NOT NULL THEN
    NEW.leg := requested;
  END IF;
  RETURN NEW;
END;
$$;

-- Fires before pickup_deliveries_set_schedule and pickup_deliveries_validate_driver_capacity (alphabetical order).
DROP TRIGGER IF EXISTS pickup_deliveries_apply_leg ON public.pickup_deliveries;
CREATE TRIGGER pickup_deliveries_apply_leg
  BEFORE INSERT ON public.pickup_deliveries
  FOR EACH ROW EXECUTE FUNCTION public.apply_pickup_leg_setting();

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
        AND pd.leg IN ('BOTH', 'PICKUP_ONLY')
        AND pd.appointment_id IS DISTINCT FROM p_exclude_appointment
    UNION ALL
    SELECT pd.planned_delivery_at
      FROM public.pickup_deliveries AS pd
      WHERE pd.tenant_id = p_tenant_id
        AND pd.status NOT IN ('CANCELED', 'DELIVERED')
        AND pd.leg IN ('BOTH', 'DELIVERY_ONLY')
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
  IF (NEW.leg IN ('BOTH', 'PICKUP_ONLY')
        AND public.pickup_stop_overlap_count(NEW.tenant_id, NEW.planned_pickup_at, NEW.appointment_id) >= driver_count)
     OR (NEW.leg IN ('BOTH', 'DELIVERY_ONLY')
        AND public.pickup_stop_overlap_count(NEW.tenant_id, NEW.planned_delivery_at, NEW.appointment_id) >= driver_count) THEN
    RAISE EXCEPTION 'pickup driver capacity reached' USING ERRCODE = '23P01';
  END IF;
  RETURN NEW;
END;
$$;

-- Creates the appointment (all validations of create_appointment_if_available) with the chosen leg.
CREATE OR REPLACE FUNCTION public.create_appointment_with_pickup_leg(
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
  p_source TEXT DEFAULT 'MANUAL',
  p_pickup_leg TEXT DEFAULT 'BOTH'
)
RETURNS SETOF public.appointments
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF p_pickup_leg IS NULL OR p_pickup_leg NOT IN ('BOTH', 'PICKUP_ONLY', 'DELIVERY_ONLY') THEN
    RAISE EXCEPTION 'invalid pickup leg' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('app.pickup_leg', p_pickup_leg, true);
  RETURN QUERY SELECT * FROM public.create_appointment_if_available(
    p_tenant_id, p_customer_id, p_pet_id, p_service_id, p_professional_id,
    p_starts_at, p_ends_at, p_requires_pickup, p_notes, p_pickup_address, p_pickup_notes, p_source
  );
  PERFORM set_config('app.pickup_leg', '', true);
END;
$$;

REVOKE ALL ON FUNCTION public.create_appointment_with_pickup_leg(
  UUID, UUID, UUID, UUID, UUID, TIMESTAMPTZ, TIMESTAMPTZ, BOOLEAN, TEXT, TEXT, TEXT, TEXT, TEXT
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_appointment_with_pickup_leg(
  UUID, UUID, UUID, UUID, UUID, TIMESTAMPTZ, TIMESTAMPTZ, BOOLEAN, TEXT, TEXT, TEXT, TEXT, TEXT
) TO authenticated, service_role;

-- add_pickup_to_appointment gains the leg (the old 5-argument version is replaced, not overloaded).
DROP FUNCTION IF EXISTS public.add_pickup_to_appointment(UUID, UUID, UUID, TEXT, TEXT);

CREATE FUNCTION public.add_pickup_to_appointment(
  p_tenant_id UUID,
  p_appointment_id UUID,
  p_customer_id UUID,
  p_pickup_address TEXT,
  p_pickup_notes TEXT DEFAULT NULL,
  p_leg TEXT DEFAULT 'BOTH'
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
  IF p_leg IS NULL OR p_leg NOT IN ('BOTH', 'PICKUP_ONLY', 'DELIVERY_ONLY') THEN
    RAISE EXCEPTION 'invalid pickup leg' USING ERRCODE = '23514';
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

  INSERT INTO public.pickup_deliveries (tenant_id, appointment_id, address_line, notes, leg)
  VALUES (p_tenant_id, p_appointment_id, btrim(p_pickup_address), p_pickup_notes, p_leg)
  RETURNING * INTO created;
  UPDATE public.appointments SET requires_pickup = TRUE WHERE tenant_id = p_tenant_id AND id = p_appointment_id;
  RETURN NEXT created;
END;
$$;
REVOKE ALL ON FUNCTION public.add_pickup_to_appointment(UUID, UUID, UUID, TEXT, TEXT, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.add_pickup_to_appointment(UUID, UUID, UUID, TEXT, TEXT, TEXT) TO authenticated, service_role;
