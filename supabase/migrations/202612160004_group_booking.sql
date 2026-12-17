-- Bloco R: vários pets do mesmo cliente em uma única confirmação.
-- Cada pet continua com o seu próprio agendamento (duração e preço por raça/porte); os agendamentos
-- do mesmo pedido compartilham booking_group_id. A criação é atômica: se um pet não couber
-- (horário, atendente, motorista), nenhum dos agendamentos é criado.

ALTER TABLE public.appointments
  ADD COLUMN IF NOT EXISTS booking_group_id UUID;

CREATE INDEX IF NOT EXISTS appointments_tenant_booking_group_idx
  ON public.appointments (tenant_id, booking_group_id)
  WHERE booking_group_id IS NOT NULL;

COMMENT ON COLUMN public.appointments.booking_group_id IS
  'Agendamentos criados juntos para o mesmo cliente (vários pets em uma confirmação); NULL = agendamento isolado.';

-- Items: JSON array of 2 to 4 objects {pet_id, service_id, professional_id, starts_at, ends_at, notes}.
-- Every item goes through create_appointment_if_available (all of its validations and constraints), in the
-- same transaction, so the whole group succeeds or fails together.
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
BEGIN
  IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array'
     OR jsonb_array_length(p_items) < 2 OR jsonb_array_length(p_items) > 4 THEN
    RAISE EXCEPTION 'invalid appointment group' USING ERRCODE = '23514';
  END IF;
  IF p_pickup_leg IS NULL OR p_pickup_leg NOT IN ('BOTH', 'PICKUP_ONLY', 'DELIVERY_ONLY') THEN
    RAISE EXCEPTION 'invalid pickup leg' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('app.pickup_leg', p_pickup_leg, true);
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
  PERFORM set_config('app.pickup_leg', '', true);
END;
$$;

REVOKE ALL ON FUNCTION public.create_appointment_group(UUID, UUID, JSONB, BOOLEAN, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_appointment_group(UUID, UUID, JSONB, BOOLEAN, TEXT, TEXT, TEXT, TEXT) TO authenticated, service_role;
