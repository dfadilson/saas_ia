-- Service catalog variants and tenant-specific breed guidance.
-- Tenant-scoped composite keys prevent cross-tenant references even if API code errs.

CREATE TABLE public.tenant_breeds (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  name TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
  species TEXT NOT NULL DEFAULT 'DOG' CHECK (species IN ('DOG', 'CAT', 'OTHER')),
  default_size TEXT NOT NULL CHECK (default_size IN ('SMALL', 'MEDIUM', 'LARGE', 'GIANT')),
  coat_type TEXT NOT NULL DEFAULT 'SHORT' CHECK (coat_type IN ('SHORT', 'MEDIUM', 'LONG', 'DOUBLE_COAT')),
  notes TEXT,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT tenant_breeds_tenant_id_id_unique UNIQUE (tenant_id, id)
);

CREATE UNIQUE INDEX tenant_breeds_tenant_lower_name_unique
  ON public.tenant_breeds (tenant_id, lower(name));
CREATE INDEX tenant_breeds_tenant_active_name_idx
  ON public.tenant_breeds (tenant_id, is_active, name);

CREATE TABLE public.service_variants (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  service_id UUID NOT NULL,
  pet_size TEXT NOT NULL CHECK (pet_size IN ('SMALL', 'MEDIUM', 'LARGE', 'GIANT', 'ALL')),
  price NUMERIC(10,2) NOT NULL CHECK (price >= 0),
  duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT service_variants_tenant_service_fk FOREIGN KEY (tenant_id, service_id)
    REFERENCES public.services (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT service_variants_tenant_id_id_unique UNIQUE (tenant_id, id),
  CONSTRAINT service_variants_service_size_unique UNIQUE (service_id, pet_size)
);
CREATE INDEX service_variants_tenant_service_idx ON public.service_variants (tenant_id, service_id);

CREATE TABLE public.breed_service_rules (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  breed_id UUID NOT NULL,
  service_id UUID NOT NULL,
  custom_duration_minutes INTEGER CHECK (custom_duration_minutes > 0),
  custom_price NUMERIC(10,2) CHECK (custom_price >= 0),
  notes_for_ai TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT breed_service_rules_tenant_breed_fk FOREIGN KEY (tenant_id, breed_id)
    REFERENCES public.tenant_breeds (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT breed_service_rules_tenant_service_fk FOREIGN KEY (tenant_id, service_id)
    REFERENCES public.services (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT breed_service_rules_breed_service_unique UNIQUE (breed_id, service_id),
  CONSTRAINT breed_service_rules_tenant_id_id_unique UNIQUE (tenant_id, id),
  CONSTRAINT breed_service_rules_has_override CHECK (
    custom_duration_minutes IS NOT NULL OR custom_price IS NOT NULL OR notes_for_ai IS NOT NULL
  )
);
CREATE INDEX breed_service_rules_tenant_service_idx
  ON public.breed_service_rules (tenant_id, service_id, breed_id);

ALTER TABLE public.services
  ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.pets
  ADD COLUMN IF NOT EXISTS size TEXT,
  ADD COLUMN IF NOT EXISTS breed_id UUID;
ALTER TABLE public.pets
  -- Preserve any legacy free-text sizes while enforcing the enum on new/changed rows.
  ADD CONSTRAINT pets_size_allowed CHECK (size IS NULL OR size IN ('SMALL', 'MEDIUM', 'LARGE', 'GIANT')) NOT VALID,
  ADD CONSTRAINT pets_tenant_breed_fk FOREIGN KEY (tenant_id, breed_id)
    REFERENCES public.tenant_breeds (tenant_id, id) ON DELETE SET NULL (breed_id);
CREATE INDEX pets_tenant_breed_idx ON public.pets (tenant_id, breed_id);

CREATE TRIGGER tenant_breeds_set_updated_at BEFORE UPDATE ON public.tenant_breeds
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER service_variants_set_updated_at BEFORE UPDATE ON public.service_variants
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER breed_service_rules_set_updated_at BEFORE UPDATE ON public.breed_service_rules
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.tenant_breeds ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tenant_breeds FORCE ROW LEVEL SECURITY;
ALTER TABLE public.service_variants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.service_variants FORCE ROW LEVEL SECURITY;
ALTER TABLE public.breed_service_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.breed_service_rules FORCE ROW LEVEL SECURITY;

CREATE FUNCTION public.can_manage_catalog(p_tenant_id UUID)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT public.has_tenant_role(p_tenant_id, ARRAY['MANAGER']::public.tenant_role[])
    OR (
      public.has_tenant_role(p_tenant_id, ARRAY['TENANT_ADMIN']::public.tenant_role[])
      AND (auth.jwt() ->> 'aal') = 'aal2'
    );
$$;
REVOKE ALL ON FUNCTION public.can_manage_catalog(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.can_manage_catalog(UUID) TO authenticated;

-- Existing service writes also need the database-level MFA check so direct
-- PostgREST calls cannot bypass the FastAPI dependency.
DROP POLICY services_manage_admin_manager ON public.services;
CREATE POLICY services_manage_admin_manager ON public.services
  FOR ALL TO authenticated
  USING (public.can_manage_catalog(tenant_id))
  WITH CHECK (public.can_manage_catalog(tenant_id));

CREATE POLICY tenant_breeds_read_member ON public.tenant_breeds
  FOR SELECT TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST', 'PROFESSIONAL']::public.tenant_role[]));
CREATE POLICY tenant_breeds_write_admin_manager ON public.tenant_breeds
  FOR ALL TO authenticated
  USING (public.can_manage_catalog(tenant_id))
  WITH CHECK (public.can_manage_catalog(tenant_id));

CREATE POLICY service_variants_read_member ON public.service_variants
  FOR SELECT TO authenticated
  USING (
    public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST']::public.tenant_role[])
    OR public.professional_assigned_to_service(service_variants.tenant_id, service_variants.service_id)
  );
CREATE POLICY service_variants_write_admin_manager ON public.service_variants
  FOR ALL TO authenticated
  USING (public.can_manage_catalog(tenant_id))
  WITH CHECK (public.can_manage_catalog(tenant_id));

CREATE POLICY breed_service_rules_read_member ON public.breed_service_rules
  FOR SELECT TO authenticated
  USING (public.has_tenant_role(tenant_id, ARRAY['TENANT_ADMIN', 'MANAGER', 'RECEPTIONIST', 'PROFESSIONAL']::public.tenant_role[]));
CREATE POLICY breed_service_rules_write_admin_manager ON public.breed_service_rules
  FOR ALL TO authenticated
  USING (public.can_manage_catalog(tenant_id))
  WITH CHECK (public.can_manage_catalog(tenant_id));

GRANT SELECT, INSERT, UPDATE, DELETE ON public.tenant_breeds, public.service_variants, public.breed_service_rules TO authenticated;

CREATE OR REPLACE FUNCTION public.seed_default_tenant_breeds(p_tenant_id UUID)
RETURNS VOID
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  INSERT INTO public.tenant_breeds (tenant_id, name, species, default_size, coat_type)
  VALUES
    (p_tenant_id, 'SRD / Vira-lata', 'DOG', 'MEDIUM', 'SHORT'),
    (p_tenant_id, 'Shih Tzu', 'DOG', 'SMALL', 'LONG'),
    (p_tenant_id, 'Yorkshire Terrier', 'DOG', 'SMALL', 'LONG'),
    (p_tenant_id, 'Maltês', 'DOG', 'SMALL', 'LONG'),
    (p_tenant_id, 'Lhasa Apso', 'DOG', 'SMALL', 'LONG'),
    (p_tenant_id, 'Pug', 'DOG', 'SMALL', 'SHORT'),
    (p_tenant_id, 'Spitz Alemão', 'DOG', 'SMALL', 'DOUBLE_COAT'),
    (p_tenant_id, 'Pinscher', 'DOG', 'SMALL', 'SHORT'),
    (p_tenant_id, 'Dachshund', 'DOG', 'SMALL', 'SHORT'),
    (p_tenant_id, 'Bulldog Francês', 'DOG', 'MEDIUM', 'SHORT'),
    (p_tenant_id, 'Beagle', 'DOG', 'MEDIUM', 'SHORT'),
    (p_tenant_id, 'Cocker Spaniel', 'DOG', 'MEDIUM', 'LONG'),
    (p_tenant_id, 'Poodle', 'DOG', 'MEDIUM', 'LONG'),
    (p_tenant_id, 'Border Collie', 'DOG', 'MEDIUM', 'DOUBLE_COAT'),
    (p_tenant_id, 'Husky Siberiano', 'DOG', 'LARGE', 'DOUBLE_COAT'),
    (p_tenant_id, 'Golden Retriever', 'DOG', 'LARGE', 'DOUBLE_COAT'),
    (p_tenant_id, 'Labrador Retriever', 'DOG', 'LARGE', 'SHORT'),
    (p_tenant_id, 'Pastor Alemão', 'DOG', 'LARGE', 'DOUBLE_COAT'),
    (p_tenant_id, 'Boxer', 'DOG', 'LARGE', 'SHORT'),
    (p_tenant_id, 'Rottweiler', 'DOG', 'LARGE', 'SHORT'),
    (p_tenant_id, 'Chow Chow', 'DOG', 'LARGE', 'DOUBLE_COAT'),
    (p_tenant_id, 'Gato SRD', 'CAT', 'MEDIUM', 'SHORT'),
    (p_tenant_id, 'Gato Persa', 'CAT', 'MEDIUM', 'LONG'),
    (p_tenant_id, 'Gato Siamês', 'CAT', 'MEDIUM', 'SHORT'),
    (p_tenant_id, 'Gato Maine Coon', 'CAT', 'GIANT', 'LONG')
  ON CONFLICT DO NOTHING;
$$;

REVOKE ALL ON FUNCTION public.seed_default_tenant_breeds(UUID) FROM PUBLIC, anon, authenticated;

CREATE FUNCTION public.seed_tenant_breeds_after_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
  PERFORM public.seed_default_tenant_breeds(NEW.id);
  RETURN NEW;
END;
$$;
CREATE TRIGGER tenants_seed_default_breeds AFTER INSERT ON public.tenants
  FOR EACH ROW EXECUTE FUNCTION public.seed_tenant_breeds_after_insert();

DO $$
DECLARE tenant_row RECORD;
BEGIN
  FOR tenant_row IN SELECT id FROM public.tenants LOOP
    PERFORM public.seed_default_tenant_breeds(tenant_row.id);
  END LOOP;
END;
$$;

COMMENT ON TABLE public.tenant_breeds IS 'Editable breed and coat suggestions scoped to a tenant; seeded values are indicative, not veterinary guidance.';
COMMENT ON COLUMN public.pets.breed_id IS 'Optional tenant-scoped breed guide reference; the legacy free-text breed column remains for compatibility.';
COMMENT ON TABLE public.service_variants IS 'Optional per-size prices and durations. Legacy service values remain the fallback.';
