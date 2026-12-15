-- Bloco F: Guia de Pets.
-- 1) A breed x service cell may be marked "not applicable" (e.g. shaving a Husky).
-- 2) Pet shops receive default avulso services (inactive until a price is set).

ALTER TABLE public.breed_service_rules
  ADD COLUMN IF NOT EXISTS is_applicable BOOLEAN NOT NULL DEFAULT TRUE;

ALTER TABLE public.breed_service_rules
  DROP CONSTRAINT IF EXISTS breed_service_rules_has_override;
ALTER TABLE public.breed_service_rules
  ADD CONSTRAINT breed_service_rules_has_override CHECK (
    is_applicable = FALSE
    OR custom_duration_minutes IS NOT NULL
    OR custom_price IS NOT NULL
    OR notes_for_ai IS NOT NULL
  );
ALTER TABLE public.breed_service_rules
  ADD CONSTRAINT breed_service_rules_na_has_no_values CHECK (
    is_applicable = TRUE OR (custom_duration_minutes IS NULL AND custom_price IS NULL)
  );

COMMENT ON COLUMN public.breed_service_rules.is_applicable IS
  'FALSE means the service is not offered for this breed; price and duration must be empty.';

CREATE OR REPLACE FUNCTION public.seed_default_pet_services(p_tenant_id UUID)
RETURNS VOID
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  INSERT INTO public.services (tenant_id, name, duration_minutes, price_cents, is_active)
  SELECT p_tenant_id, d.name, d.duration_minutes, 0, FALSE
  FROM (VALUES
    ('Banho', 60),
    ('Tosa', 60),
    ('Tosa higiênica', 30),
    ('Hidratação comum', 30),
    ('Hidratação premium', 45),
    ('Corte de unhas', 15),
    ('Limpeza de ouvido', 15),
    ('Escovação de dentes', 15)
  ) AS d(name, duration_minutes)
  WHERE NOT EXISTS (
    SELECT 1 FROM public.services s
    WHERE s.tenant_id = p_tenant_id AND lower(btrim(s.name)) = lower(d.name)
  );
$$;
REVOKE ALL ON FUNCTION public.seed_default_pet_services(UUID) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.seed_tenant_breeds_after_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF NEW.vertical_type = 'PETSHOP' THEN
    PERFORM public.seed_default_tenant_breeds(NEW.id);
    PERFORM public.seed_default_pet_services(NEW.id);
  END IF;
  RETURN NEW;
END;
$$;

DO $$
DECLARE tenant_row RECORD;
BEGIN
  FOR tenant_row IN SELECT id FROM public.tenants WHERE vertical_type = 'PETSHOP' LOOP
    PERFORM public.seed_default_pet_services(tenant_row.id);
  END LOOP;
END;
$$;
