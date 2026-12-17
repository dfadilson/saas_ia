-- Anonymous site visit counters for the public sites (zuxoia vitrine and cliente login).
-- Platform-level marketing metric: NOT tenant data, so there is no tenant_id here.
-- Only aggregated counters are stored: no IP address, user agent, cookie or visitor id.

CREATE TABLE public.site_visit_daily (
  day DATE NOT NULL,
  site TEXT NOT NULL CHECK (site IN ('zuxoia', 'cliente')),
  source TEXT NOT NULL CHECK (source ~ '^[a-z0-9][a-z0-9_.-]{0,39}$'),
  campaign TEXT NOT NULL DEFAULT '' CHECK (campaign = '' OR campaign ~ '^[a-z0-9][a-z0-9_.-]{0,39}$'),
  visits INTEGER NOT NULL DEFAULT 0 CHECK (visits >= 0),
  uniques INTEGER NOT NULL DEFAULT 0 CHECK (uniques >= 0),
  PRIMARY KEY (day, site, source, campaign)
);

ALTER TABLE public.site_visit_daily ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.site_visit_daily FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.site_visit_daily FROM PUBLIC, anon, authenticated;
-- Reads go through the platform-owner endpoint (service role); writes only through record_site_visit().
GRANT SELECT ON public.site_visit_daily TO service_role;

CREATE OR REPLACE FUNCTION public.record_site_visit(
  p_site TEXT,
  p_source TEXT,
  p_campaign TEXT,
  p_is_new_visitor BOOLEAN
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  visit_day DATE := (now() AT TIME ZONE 'America/Sao_Paulo')::DATE;
  source_value TEXT := coalesce(p_source, 'direto');
  campaign_value TEXT := coalesce(p_campaign, '');
  combos INTEGER;
BEGIN
  IF p_site IS NULL OR p_site NOT IN ('zuxoia', 'cliente') THEN
    RAISE EXCEPTION 'invalid site' USING ERRCODE = '22023';
  END IF;
  IF source_value !~ '^[a-z0-9][a-z0-9_.-]{0,39}$' THEN
    source_value := 'outros';
  END IF;
  IF campaign_value <> '' AND campaign_value !~ '^[a-z0-9][a-z0-9_.-]{0,39}$' THEN
    campaign_value := '';
  END IF;

  -- Bound the number of distinct source/campaign labels per day and site so a flood of
  -- made-up UTM values cannot grow the table: new labels past the cap fall into "outros".
  IF NOT EXISTS (
    SELECT 1 FROM public.site_visit_daily
    WHERE day = visit_day AND site = p_site AND source = source_value AND campaign = campaign_value
  ) THEN
    SELECT count(*) INTO combos FROM public.site_visit_daily WHERE day = visit_day AND site = p_site;
    IF combos >= 200 THEN
      source_value := 'outros';
      campaign_value := '';
    END IF;
  END IF;

  INSERT INTO public.site_visit_daily (day, site, source, campaign, visits, uniques)
  VALUES (visit_day, p_site, source_value, campaign_value, 1, CASE WHEN p_is_new_visitor THEN 1 ELSE 0 END)
  ON CONFLICT (day, site, source, campaign) DO UPDATE SET
    visits = public.site_visit_daily.visits + 1,
    uniques = public.site_visit_daily.uniques + CASE WHEN p_is_new_visitor THEN 1 ELSE 0 END;
END;
$$;
REVOKE ALL ON FUNCTION public.record_site_visit(TEXT, TEXT, TEXT, BOOLEAN) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_site_visit(TEXT, TEXT, TEXT, BOOLEAN) TO service_role;
