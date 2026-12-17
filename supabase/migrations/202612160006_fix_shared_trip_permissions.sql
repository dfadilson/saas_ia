-- Correção da 202612160005: as funções auxiliares da viagem compartilhada (refresh_pickup_trip e
-- assert_pickup_trip_capacity) tiveram o EXECUTE revogado de todos, mas quem as chama é
-- create_appointment_group (SECURITY INVOKER, executada como service_role pela IA do WhatsApp) e dois
-- triggers (SECURITY INVOKER). Resultado: "permission denied for function ..." e nenhum agendamento criado.
--
-- 1) service_role passa a poder executar as duas funções (só ele: elas recebem tenant_id como parâmetro e
--    não devem ser chamáveis por usuários logados).
-- 2) Os triggers que as chamam passam a SECURITY DEFINER, para funcionar também quando a equipe remarca,
--    cancela ou exclui um pet de uma viagem compartilhada.
-- 3) create_appointment_group não é usado por usuários logados; deixa de ser executável por authenticated
--    (a criação em grupo é feita pela IA, com service_role).

GRANT EXECUTE ON FUNCTION public.refresh_pickup_trip(UUID, UUID) TO service_role;
GRANT EXECUTE ON FUNCTION public.assert_pickup_trip_capacity(UUID, UUID) TO service_role;

CREATE OR REPLACE FUNCTION public.sync_pickup_delivery_times()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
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

CREATE OR REPLACE FUNCTION public.refresh_trip_after_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF OLD.trip_group_id IS NOT NULL THEN
    PERFORM public.refresh_pickup_trip(OLD.tenant_id, OLD.trip_group_id);
  END IF;
  RETURN NULL;
END;
$$;

REVOKE ALL ON FUNCTION public.sync_pickup_delivery_times() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.refresh_trip_after_change() FROM PUBLIC, anon, authenticated;

REVOKE EXECUTE ON FUNCTION public.create_appointment_group(UUID, UUID, JSONB, BOOLEAN, TEXT, TEXT, TEXT, TEXT) FROM authenticated;
