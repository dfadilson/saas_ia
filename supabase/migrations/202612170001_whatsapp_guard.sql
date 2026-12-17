-- Bloco U: proteção do número de WhatsApp de cada tenant (ritmo de envio, tetos, disjuntor).
--
-- 1) whatsapp_guard_settings: limites configuráveis pelo dono da plataforma.
--    Uma linha GLOBAL (tenant_id NULL) com os padrões e, opcionalmente, uma linha por tenant
--    com ajustes (coluna NULL = herda o padrão global). Lida/escrita só pelo backend (service_role).
-- 2) whatsapp_channels: saúde da conexão (motivo da última queda, falhas seguidas) e a pausa de envio.
-- 3) record_whatsapp_send_result(): atualiza as falhas seguidas e aciona o disjuntor de forma atômica.

CREATE TABLE public.whatsapp_guard_settings (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID REFERENCES public.tenants(id) ON DELETE CASCADE,
  min_gap_ms INTEGER CHECK (min_gap_ms IS NULL OR min_gap_ms BETWEEN 500 AND 30000),
  max_gap_ms INTEGER CHECK (max_gap_ms IS NULL OR max_gap_ms BETWEEN 1000 AND 60000),
  typing_ms_per_char INTEGER CHECK (typing_ms_per_char IS NULL OR typing_ms_per_char BETWEEN 0 AND 100),
  max_typing_ms INTEGER CHECK (max_typing_ms IS NULL OR max_typing_ms BETWEEN 0 AND 15000),
  per_minute INTEGER CHECK (per_minute IS NULL OR per_minute BETWEEN 1 AND 20),
  per_hour INTEGER CHECK (per_hour IS NULL OR per_hour BETWEEN 5 AND 200),
  per_day INTEGER CHECK (per_day IS NULL OR per_day BETWEEN 20 AND 1000),
  new_number_days INTEGER CHECK (new_number_days IS NULL OR new_number_days BETWEEN 0 AND 30),
  new_number_percent INTEGER CHECK (new_number_percent IS NULL OR new_number_percent BETWEEN 10 AND 100),
  batch_wait_ms INTEGER CHECK (batch_wait_ms IS NULL OR batch_wait_ms BETWEEN 0 AND 15000),
  ai_replies_per_hour INTEGER CHECK (ai_replies_per_hour IS NULL OR ai_replies_per_hour BETWEEN 3 AND 60),
  ai_replies_per_day INTEGER CHECK (ai_replies_per_day IS NULL OR ai_replies_per_day BETWEEN 10 AND 200),
  reengagement_per_day INTEGER CHECK (reengagement_per_day IS NULL OR reengagement_per_day BETWEEN 0 AND 100),
  reengagement_min_gap_s INTEGER CHECK (reengagement_min_gap_s IS NULL OR reengagement_min_gap_s BETWEEN 10 AND 600),
  breaker_failures INTEGER CHECK (breaker_failures IS NULL OR breaker_failures BETWEEN 2 AND 20),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_by UUID,
  CONSTRAINT whatsapp_guard_gap_order CHECK (min_gap_ms IS NULL OR max_gap_ms IS NULL OR min_gap_ms <= max_gap_ms)
);

-- No máximo uma linha global e uma linha por tenant.
CREATE UNIQUE INDEX whatsapp_guard_settings_one_global_idx ON public.whatsapp_guard_settings ((true)) WHERE tenant_id IS NULL;
CREATE UNIQUE INDEX whatsapp_guard_settings_one_per_tenant_idx ON public.whatsapp_guard_settings (tenant_id) WHERE tenant_id IS NOT NULL;

-- Padrões globais (os mesmos valores usados pelo backend quando nenhuma linha existe).
INSERT INTO public.whatsapp_guard_settings (
  tenant_id, min_gap_ms, max_gap_ms, typing_ms_per_char, max_typing_ms, per_minute, per_hour, per_day,
  new_number_days, new_number_percent, batch_wait_ms, ai_replies_per_hour, ai_replies_per_day,
  reengagement_per_day, reengagement_min_gap_s, breaker_failures
) VALUES (NULL, 2000, 6000, 25, 8000, 6, 60, 300, 7, 50, 4000, 12, 40, 20, 45, 5);

ALTER TABLE public.whatsapp_guard_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.whatsapp_guard_settings FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.whatsapp_guard_settings FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.whatsapp_guard_settings TO service_role;

-- Saúde da conexão e pausa de envio (escritas só pelo backend).
ALTER TABLE public.whatsapp_channels
  ADD COLUMN connected_since TIMESTAMPTZ,
  ADD COLUMN last_disconnect_at TIMESTAMPTZ,
  ADD COLUMN last_disconnect_reason TEXT CHECK (last_disconnect_reason IS NULL OR length(last_disconnect_reason) <= 60),
  ADD COLUMN consecutive_send_failures INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_send_failures >= 0),
  ADD COLUMN send_paused BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN send_paused_at TIMESTAMPTZ,
  ADD COLUMN send_paused_reason TEXT CHECK (send_paused_reason IS NULL OR length(send_paused_reason) <= 60);

-- A equipe do tenant vê apenas o necessário para mostrar o aviso no portal.
GRANT SELECT (send_paused, send_paused_reason, last_disconnect_at, last_disconnect_reason) ON public.whatsapp_channels TO authenticated;

-- Registra o resultado de um envio. Sucesso zera as falhas seguidas; falha soma e, ao atingir o limite,
-- pausa o envio do canal. Sempre filtra por tenant_id e id do canal. Retorna TRUE se o canal está pausado.
CREATE OR REPLACE FUNCTION public.record_whatsapp_send_result(
  p_tenant_id UUID,
  p_channel_id UUID,
  p_ok BOOLEAN,
  p_threshold INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  is_paused BOOLEAN;
BEGIN
  IF p_tenant_id IS NULL OR p_channel_id IS NULL OR p_ok IS NULL OR coalesce(p_threshold, 0) < 1 THEN
    RAISE EXCEPTION 'invalid whatsapp send result' USING ERRCODE = '22023';
  END IF;

  UPDATE public.whatsapp_channels
     SET consecutive_send_failures = CASE WHEN p_ok THEN 0 ELSE consecutive_send_failures + 1 END,
         send_paused = CASE
           WHEN send_paused THEN true
           WHEN NOT p_ok AND consecutive_send_failures + 1 >= p_threshold THEN true
           ELSE false
         END,
         send_paused_at = CASE
           WHEN NOT send_paused AND NOT p_ok AND consecutive_send_failures + 1 >= p_threshold THEN now()
           ELSE send_paused_at
         END,
         send_paused_reason = CASE
           WHEN NOT send_paused AND NOT p_ok AND consecutive_send_failures + 1 >= p_threshold THEN 'send_failures'
           ELSE send_paused_reason
         END
   WHERE tenant_id = p_tenant_id AND id = p_channel_id
  RETURNING send_paused INTO is_paused;

  RETURN coalesce(is_paused, false);
END;
$$;

-- Só o backend (service_role) chama; nenhum papel de usuário.
REVOKE ALL ON FUNCTION public.record_whatsapp_send_result(UUID, UUID, BOOLEAN, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_whatsapp_send_result(UUID, UUID, BOOLEAN, INTEGER) TO service_role;
