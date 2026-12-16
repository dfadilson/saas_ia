-- Corrige a criação de estabelecimentos: o backend envia o módulo opcional "services" (catálogo de serviços),
-- mas a função só aceitava pets, pickup_delivery e instagram e rejeitava o cadastro com "invalid tenant modules".
-- Mesma assinatura e mesmas regras de antes; apenas "services" passa a ser uma chave permitida.
CREATE OR REPLACE FUNCTION public.create_tenant_for_platform_owner(
  p_name TEXT,
  p_slug TEXT,
  p_vertical_type TEXT,
  p_enabled_modules JSONB,
  p_owner_user_id UUID
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
DECLARE
  created_tenant_id UUID;
BEGIN
  IF NOT public.is_platform_owner() OR auth.jwt() ->> 'aal' IS DISTINCT FROM 'aal2' THEN
    RAISE EXCEPTION 'platform owner with MFA required' USING ERRCODE = '42501';
  END IF;
  IF p_vertical_type NOT IN ('PETSHOP', 'BARBEARIA')
    OR jsonb_typeof(p_enabled_modules) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'invalid tenant configuration' USING ERRCODE = '23514';
  END IF;
  IF EXISTS (
    SELECT 1 FROM jsonb_each(p_enabled_modules) AS module(key, value)
    WHERE module.key NOT IN ('pets', 'pickup_delivery', 'instagram', 'services')
       OR jsonb_typeof(module.value) IS DISTINCT FROM 'boolean'
  ) OR (p_vertical_type <> 'PETSHOP' AND (
    COALESCE(p_enabled_modules -> 'pets', 'false'::jsonb) = 'true'::jsonb
    OR COALESCE(p_enabled_modules -> 'pickup_delivery', 'false'::jsonb) = 'true'::jsonb
  )) THEN
    RAISE EXCEPTION 'invalid tenant modules for vertical' USING ERRCODE = '23514';
  END IF;

  INSERT INTO public.tenants (name, slug, vertical_type, enabled_modules)
  VALUES (p_name, p_slug, p_vertical_type, p_enabled_modules)
  RETURNING id INTO created_tenant_id;

  INSERT INTO public.tenant_memberships (tenant_id, user_id, role, is_active)
  VALUES (created_tenant_id, p_owner_user_id, 'TENANT_ADMIN', TRUE);

  RETURN created_tenant_id;
END;
$$;

REVOKE ALL ON FUNCTION public.create_tenant_for_platform_owner(TEXT, TEXT, TEXT, JSONB, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.create_tenant_for_platform_owner(TEXT, TEXT, TEXT, JSONB, UUID) TO authenticated;
