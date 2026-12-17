-- Daily AI (Gemini) usage per tenant: calls, tokens and failures. Counters only, no message content.
-- Read by the platform owner (admin panel) through the service role; written through record_ai_usage().

CREATE TABLE public.ai_usage_daily (
  day DATE NOT NULL,
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('chat', 'audio', 'image')),
  calls INTEGER NOT NULL DEFAULT 0 CHECK (calls >= 0),
  input_tokens BIGINT NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
  output_tokens BIGINT NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
  errors INTEGER NOT NULL DEFAULT 0 CHECK (errors >= 0),
  last_error_at TIMESTAMPTZ,
  last_error_code TEXT CHECK (last_error_code IS NULL OR length(last_error_code) <= 40),
  PRIMARY KEY (day, tenant_id, kind)
);

CREATE INDEX ai_usage_daily_tenant_idx ON public.ai_usage_daily (tenant_id, day DESC);

ALTER TABLE public.ai_usage_daily ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ai_usage_daily FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.ai_usage_daily FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.ai_usage_daily TO service_role;

CREATE OR REPLACE FUNCTION public.record_ai_usage(
  p_tenant_id UUID,
  p_kind TEXT,
  p_calls INTEGER,
  p_input_tokens BIGINT,
  p_output_tokens BIGINT,
  p_errors INTEGER,
  p_error_code TEXT
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  usage_day DATE := (now() AT TIME ZONE 'America/Sao_Paulo')::DATE;
  has_error BOOLEAN := coalesce(p_errors, 0) > 0;
BEGIN
  IF p_tenant_id IS NULL OR p_kind IS NULL OR p_kind NOT IN ('chat', 'audio', 'image') THEN
    RAISE EXCEPTION 'invalid ai usage' USING ERRCODE = '22023';
  END IF;
  IF coalesce(p_calls, 0) < 0 OR coalesce(p_input_tokens, 0) < 0 OR coalesce(p_output_tokens, 0) < 0 OR coalesce(p_errors, 0) < 0 THEN
    RAISE EXCEPTION 'invalid ai usage' USING ERRCODE = '22023';
  END IF;

  INSERT INTO public.ai_usage_daily (day, tenant_id, kind, calls, input_tokens, output_tokens, errors, last_error_at, last_error_code)
  VALUES (
    usage_day, p_tenant_id, p_kind,
    coalesce(p_calls, 0), coalesce(p_input_tokens, 0), coalesce(p_output_tokens, 0), coalesce(p_errors, 0),
    CASE WHEN has_error THEN now() END,
    CASE WHEN has_error THEN left(p_error_code, 40) END
  )
  ON CONFLICT (day, tenant_id, kind) DO UPDATE SET
    calls = public.ai_usage_daily.calls + EXCLUDED.calls,
    input_tokens = public.ai_usage_daily.input_tokens + EXCLUDED.input_tokens,
    output_tokens = public.ai_usage_daily.output_tokens + EXCLUDED.output_tokens,
    errors = public.ai_usage_daily.errors + EXCLUDED.errors,
    last_error_at = CASE WHEN has_error THEN now() ELSE public.ai_usage_daily.last_error_at END,
    last_error_code = CASE WHEN has_error THEN left(p_error_code, 40) ELSE public.ai_usage_daily.last_error_code END;
END;
$$;
REVOKE ALL ON FUNCTION public.record_ai_usage(UUID, TEXT, INTEGER, BIGINT, BIGINT, INTEGER, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_ai_usage(UUID, TEXT, INTEGER, BIGINT, BIGINT, INTEGER, TEXT) TO service_role;
