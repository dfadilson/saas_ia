-- Measure token savings: store implicit-cache hits and thinking tokens next to the existing counters.
-- cached_tokens is a SUBSET of input_tokens and thinking_tokens a SUBSET of output_tokens (totals do not change).
-- Counters only, no message content. Safe to run on live data: new columns default to 0.

ALTER TABLE public.ai_usage_daily
  ADD COLUMN IF NOT EXISTS cached_tokens BIGINT NOT NULL DEFAULT 0 CHECK (cached_tokens >= 0),
  ADD COLUMN IF NOT EXISTS thinking_tokens BIGINT NOT NULL DEFAULT 0 CHECK (thinking_tokens >= 0);

DROP FUNCTION IF EXISTS public.record_ai_usage(UUID, TEXT, INTEGER, BIGINT, BIGINT, INTEGER, TEXT);

CREATE OR REPLACE FUNCTION public.record_ai_usage(
  p_tenant_id UUID,
  p_kind TEXT,
  p_calls INTEGER,
  p_input_tokens BIGINT,
  p_output_tokens BIGINT,
  p_errors INTEGER,
  p_error_code TEXT,
  p_cached_tokens BIGINT DEFAULT 0,
  p_thinking_tokens BIGINT DEFAULT 0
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
  IF coalesce(p_calls, 0) < 0 OR coalesce(p_input_tokens, 0) < 0 OR coalesce(p_output_tokens, 0) < 0 OR coalesce(p_errors, 0) < 0
     OR coalesce(p_cached_tokens, 0) < 0 OR coalesce(p_thinking_tokens, 0) < 0 THEN
    RAISE EXCEPTION 'invalid ai usage' USING ERRCODE = '22023';
  END IF;

  INSERT INTO public.ai_usage_daily (day, tenant_id, kind, calls, input_tokens, output_tokens, errors, cached_tokens, thinking_tokens, last_error_at, last_error_code)
  VALUES (
    usage_day, p_tenant_id, p_kind,
    coalesce(p_calls, 0), coalesce(p_input_tokens, 0), coalesce(p_output_tokens, 0), coalesce(p_errors, 0),
    coalesce(p_cached_tokens, 0), coalesce(p_thinking_tokens, 0),
    CASE WHEN has_error THEN now() END,
    CASE WHEN has_error THEN left(p_error_code, 40) END
  )
  ON CONFLICT (day, tenant_id, kind) DO UPDATE SET
    calls = public.ai_usage_daily.calls + EXCLUDED.calls,
    input_tokens = public.ai_usage_daily.input_tokens + EXCLUDED.input_tokens,
    output_tokens = public.ai_usage_daily.output_tokens + EXCLUDED.output_tokens,
    errors = public.ai_usage_daily.errors + EXCLUDED.errors,
    cached_tokens = public.ai_usage_daily.cached_tokens + EXCLUDED.cached_tokens,
    thinking_tokens = public.ai_usage_daily.thinking_tokens + EXCLUDED.thinking_tokens,
    last_error_at = CASE WHEN has_error THEN now() ELSE public.ai_usage_daily.last_error_at END,
    last_error_code = CASE WHEN has_error THEN left(p_error_code, 40) ELSE public.ai_usage_daily.last_error_code END;
END;
$$;

REVOKE ALL ON FUNCTION public.record_ai_usage(UUID, TEXT, INTEGER, BIGINT, BIGINT, INTEGER, TEXT, BIGINT, BIGINT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_ai_usage(UUID, TEXT, INTEGER, BIGINT, BIGINT, INTEGER, TEXT, BIGINT, BIGINT) TO service_role;
