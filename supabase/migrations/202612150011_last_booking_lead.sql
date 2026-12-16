-- Antecedência do último agendamento: o último horário oferecido no dia começa pelo menos N minutos antes do fechamento.
-- 0 = sem regra extra (o atendimento só precisa terminar até o fechamento).
ALTER TABLE public.tenants
  ADD COLUMN IF NOT EXISTS last_booking_lead_minutes SMALLINT NOT NULL DEFAULT 0
    CHECK (last_booking_lead_minutes IN (0, 15, 30, 60, 120));

GRANT UPDATE (last_booking_lead_minutes) ON public.tenants TO service_role;

COMMENT ON COLUMN public.tenants.last_booking_lead_minutes IS
  'Minutes before closing time after which no new appointment may start (0 = only the end-by-closing rule applies).';
