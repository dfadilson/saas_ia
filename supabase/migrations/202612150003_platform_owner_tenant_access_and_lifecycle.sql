-- Acesso total do PLATFORM_OWNER aos tenants ativos e exclusão controlada de tenants.
--
-- 1) O RLS dos dados do tenant depende de has_tenant_role()/is_tenant_member(). Em vez de
--    editar dezenas de policies, essas duas funções passam a reconhecer o PLATFORM_OWNER
--    com MFA (aal2) como membro com qualquer papel de tenants ATIVOS. Sem aal2, nada muda.
-- 2) Excluir tenant: audit_logs é append-only e referenciava tenants por FK; o histórico de
--    auditoria precisa sobreviver à exclusão, então a FK é removida (a coluna continua).
-- 3) A exclusão em cascata não pode ser barrada pelo gatilho "último administrador ativo".

CREATE OR REPLACE FUNCTION public.is_platform_owner_aal2()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT public.is_platform_owner() AND COALESCE(auth.jwt() ->> 'aal', '') = 'aal2';
$$;
REVOKE ALL ON FUNCTION public.is_platform_owner_aal2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.is_platform_owner_aal2() TO authenticated;

CREATE OR REPLACE FUNCTION public.is_tenant_member(p_tenant_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1
    FROM public.tenant_memberships AS tm
    JOIN public.tenants AS t ON t.id = tm.tenant_id
    WHERE tm.tenant_id = p_tenant_id
      AND tm.user_id = auth.uid()
      AND tm.is_active
      AND t.is_active
  ) OR (
    public.is_platform_owner_aal2()
    AND EXISTS (SELECT 1 FROM public.tenants AS t WHERE t.id = p_tenant_id AND t.is_active)
  );
$$;

CREATE OR REPLACE FUNCTION public.has_tenant_role(p_tenant_id UUID, p_roles public.tenant_role[])
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
  SELECT EXISTS (
    SELECT 1
    FROM public.tenant_memberships AS tm
    JOIN public.tenants AS t ON t.id = tm.tenant_id
    WHERE tm.tenant_id = p_tenant_id
      AND tm.user_id = auth.uid()
      AND tm.is_active
      AND t.is_active
      AND tm.role = ANY (p_roles)
  ) OR (
    public.is_platform_owner_aal2()
    AND EXISTS (SELECT 1 FROM public.tenants AS t WHERE t.id = p_tenant_id AND t.is_active)
  );
$$;

-- O histórico de auditoria sobrevive à exclusão do tenant (a tabela segue append-only).
ALTER TABLE public.audit_logs DROP CONSTRAINT IF EXISTS audit_logs_tenant_id_fkey;

-- Mantém a proteção do último administrador, exceto quando o próprio tenant está sendo removido.
CREATE OR REPLACE FUNCTION public.protect_last_active_tenant_admin()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  active_admin_count INTEGER;
BEGIN
  IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM public.tenants WHERE id = OLD.tenant_id) THEN
    RETURN OLD;
  END IF;
  IF OLD.role = 'TENANT_ADMIN' AND OLD.is_active
    AND (TG_OP = 'DELETE' OR NEW.role <> 'TENANT_ADMIN' OR NOT NEW.is_active) THEN
    PERFORM pg_advisory_xact_lock(hashtext(OLD.tenant_id::text), hashtext('last-tenant-admin'));
    SELECT count(*) INTO active_admin_count
    FROM public.tenant_memberships
    WHERE tenant_id = OLD.tenant_id
      AND role = 'TENANT_ADMIN'
      AND is_active
      AND user_id <> OLD.user_id;
    IF active_admin_count = 0 THEN
      RAISE EXCEPTION 'tenant must retain an active administrator' USING ERRCODE = '23514';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;

-- Exclusão definitiva: só PLATFORM_OWNER com MFA, e só de tenant já desativado.
CREATE OR REPLACE FUNCTION public.delete_tenant_for_platform_owner(p_tenant_id UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, auth
AS $$
BEGIN
  IF NOT public.is_platform_owner_aal2() THEN
    RAISE EXCEPTION 'platform owner with MFA required' USING ERRCODE = '42501';
  END IF;
  IF EXISTS (SELECT 1 FROM public.tenants WHERE id = p_tenant_id AND is_active) THEN
    RAISE EXCEPTION 'tenant must be deactivated before deletion' USING ERRCODE = '23514';
  END IF;
  DELETE FROM public.tenants WHERE id = p_tenant_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'tenant not found' USING ERRCODE = 'P0002';
  END IF;
END;
$$;
REVOKE ALL ON FUNCTION public.delete_tenant_for_platform_owner(UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.delete_tenant_for_platform_owner(UUID) TO authenticated;
