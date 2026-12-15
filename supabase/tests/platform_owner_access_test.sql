-- Run against a local Supabase database as postgres after applying all migrations.
-- Synthetic data only; everything is rolled back at the end. Any failed assertion raises an exception.
BEGIN;

INSERT INTO auth.users (id, aud, role, email, encrypted_password, email_confirmed_at, raw_app_meta_data, raw_user_meta_data, created_at, updated_at)
VALUES
  ('c0000000-0000-4000-8000-0000000000a1', 'authenticated', 'authenticated', 'po@example.invalid', '', now(), '{}', '{}', now(), now()),
  ('a0000000-0000-4000-8000-0000000000a1', 'authenticated', 'authenticated', 'admin-a@example.invalid', '', now(), '{}', '{}', now(), now()),
  ('a0000000-0000-4000-8000-0000000000a2', 'authenticated', 'authenticated', 'recep-a@example.invalid', '', now(), '{}', '{}', now(), now()),
  ('b0000000-0000-4000-8000-0000000000b1', 'authenticated', 'authenticated', 'admin-b@example.invalid', '', now(), '{}', '{}', now(), now());

INSERT INTO public.platform_users (user_id, role, is_active) VALUES ('c0000000-0000-4000-8000-0000000000a1', 'PLATFORM_OWNER', TRUE);

INSERT INTO public.tenants (id, name, slug) VALUES
  ('a1000000-0000-4000-8000-0000000000a1', 'Pet Shop A', 'po-test-a'),
  ('b1000000-0000-4000-8000-0000000000b1', 'Pet Shop B', 'po-test-b');

INSERT INTO public.tenant_memberships (tenant_id, user_id, role, is_active) VALUES
  ('a1000000-0000-4000-8000-0000000000a1', 'a0000000-0000-4000-8000-0000000000a1', 'TENANT_ADMIN', TRUE),
  ('a1000000-0000-4000-8000-0000000000a1', 'a0000000-0000-4000-8000-0000000000a2', 'RECEPTIONIST', TRUE),
  ('b1000000-0000-4000-8000-0000000000b1', 'b0000000-0000-4000-8000-0000000000b1', 'TENANT_ADMIN', TRUE);

INSERT INTO public.customers (id, tenant_id, full_name, phone_e164) VALUES
  ('a2000000-0000-4000-8000-0000000000a1', 'a1000000-0000-4000-8000-0000000000a1', 'Tutor A', '+5511999990001'),
  ('b2000000-0000-4000-8000-0000000000b1', 'b1000000-0000-4000-8000-0000000000b1', 'Tutor B', '+5511999990002');
INSERT INTO public.pets (tenant_id, customer_id, name, species) VALUES
  ('b1000000-0000-4000-8000-0000000000b1', 'b2000000-0000-4000-8000-0000000000b1', 'Rex B', 'DOG');
INSERT INTO public.whatsapp_channels (id, tenant_id, instance_name, webhook_secret_hash) VALUES
  ('b3000000-0000-4000-8000-0000000000b1', 'b1000000-0000-4000-8000-0000000000b1', 'zx-test-b', 'hash-b');
INSERT INTO public.conversations (id, tenant_id, channel_id, customer_id, remote_phone_e164) VALUES
  ('b4000000-0000-4000-8000-0000000000b1', 'b1000000-0000-4000-8000-0000000000b1', 'b3000000-0000-4000-8000-0000000000b1', 'b2000000-0000-4000-8000-0000000000b1', '+5511999990002');
INSERT INTO public.messages (tenant_id, conversation_id, direction, sender_type, content) VALUES
  ('b1000000-0000-4000-8000-0000000000b1', 'b4000000-0000-4000-8000-0000000000b1', 'INBOUND', 'CUSTOMER', 'oi');
INSERT INTO public.audit_logs (tenant_id, actor_type, action, resource_type) VALUES
  ('b1000000-0000-4000-8000-0000000000b1', 'SYSTEM', 'test.before_delete', 'tenant');

-- 1) Platform owner WITH MFA reaches every active tenant's data and can write to it.
SELECT set_config('request.jwt.claim.sub', 'c0000000-0000-4000-8000-0000000000a1', true);
SELECT set_config('request.jwt.claims', '{"sub":"c0000000-0000-4000-8000-0000000000a1","aal":"aal2"}', true);
SET LOCAL ROLE authenticated;
DO $$
BEGIN
  IF (SELECT count(*) FROM public.customers) <> 2 THEN RAISE EXCEPTION 'owner aal2 must read customers of all tenants'; END IF;
  IF (SELECT count(*) FROM public.conversations) <> 1 THEN RAISE EXCEPTION 'owner aal2 must read conversations of all tenants'; END IF;
  INSERT INTO public.customers (tenant_id, full_name, phone_e164) VALUES ('a1000000-0000-4000-8000-0000000000a1', 'Criado pelo owner', '+5511999990003');
  IF NOT public.has_tenant_role('b1000000-0000-4000-8000-0000000000b1', ARRAY['MANAGER']::public.tenant_role[]) THEN RAISE EXCEPTION 'owner aal2 must satisfy any tenant role'; END IF;
END $$;
RESET ROLE;

-- 2) Same user WITHOUT MFA sees nothing from tenants it does not belong to.
SELECT set_config('request.jwt.claims', '{"sub":"c0000000-0000-4000-8000-0000000000a1","aal":"aal1"}', true);
SET LOCAL ROLE authenticated;
DO $$
BEGIN
  IF (SELECT count(*) FROM public.customers) <> 0 THEN RAISE EXCEPTION 'owner aal1 must not read tenant data'; END IF;
  IF public.has_tenant_role('a1000000-0000-4000-8000-0000000000a1', ARRAY['TENANT_ADMIN']::public.tenant_role[]) THEN RAISE EXCEPTION 'owner aal1 must not act as tenant admin'; END IF;
END $$;
RESET ROLE;

-- 3) A regular tenant admin keeps seeing only its own tenant, and cannot delete tenants.
SELECT set_config('request.jwt.claim.sub', 'a0000000-0000-4000-8000-0000000000a1', true);
SELECT set_config('request.jwt.claims', '{"sub":"a0000000-0000-4000-8000-0000000000a1","aal":"aal2"}', true);
SET LOCAL ROLE authenticated;
DO $$
DECLARE denied BOOLEAN := FALSE;
BEGIN
  IF (SELECT count(*) FROM public.customers WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1') <> 0 THEN RAISE EXCEPTION 'tenant admin must not read another tenant'; END IF;
  IF (SELECT count(*) FROM public.customers) <> 2 THEN RAISE EXCEPTION 'tenant admin must read exactly its own customers'; END IF;
  BEGIN
    PERFORM public.delete_tenant_for_platform_owner('a1000000-0000-4000-8000-0000000000a1');
  EXCEPTION WHEN insufficient_privilege THEN denied := TRUE;
  END;
  IF NOT denied THEN RAISE EXCEPTION 'tenant admin must not delete tenants'; END IF;
END $$;
RESET ROLE;

-- 4) Owner: cannot delete an ACTIVE tenant; can after deactivating it; cascade is complete; audit survives.
SELECT set_config('request.jwt.claim.sub', 'c0000000-0000-4000-8000-0000000000a1', true);
SELECT set_config('request.jwt.claims', '{"sub":"c0000000-0000-4000-8000-0000000000a1","aal":"aal2"}', true);
SET LOCAL ROLE authenticated;
DO $$
DECLARE blocked BOOLEAN := FALSE;
BEGIN
  BEGIN
    PERFORM public.delete_tenant_for_platform_owner('b1000000-0000-4000-8000-0000000000b1');
  EXCEPTION WHEN check_violation THEN blocked := TRUE;
  END;
  IF NOT blocked THEN RAISE EXCEPTION 'an active tenant must not be deletable'; END IF;
  UPDATE public.tenants SET is_active = FALSE WHERE id = 'b1000000-0000-4000-8000-0000000000b1';
  IF NOT FOUND THEN RAISE EXCEPTION 'owner must be able to deactivate a tenant'; END IF;
  PERFORM public.delete_tenant_for_platform_owner('b1000000-0000-4000-8000-0000000000b1');
END $$;
RESET ROLE;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.tenants WHERE id = 'b1000000-0000-4000-8000-0000000000b1') THEN RAISE EXCEPTION 'tenant B still exists'; END IF;
  IF EXISTS (SELECT 1 FROM public.customers WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1')
     OR EXISTS (SELECT 1 FROM public.pets WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1')
     OR EXISTS (SELECT 1 FROM public.conversations WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1')
     OR EXISTS (SELECT 1 FROM public.messages WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1')
     OR EXISTS (SELECT 1 FROM public.whatsapp_channels WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1')
     OR EXISTS (SELECT 1 FROM public.tenant_memberships WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1')
  THEN RAISE EXCEPTION 'cascade left tenant B data behind'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.audit_logs WHERE tenant_id = 'b1000000-0000-4000-8000-0000000000b1' AND action = 'test.before_delete') THEN RAISE EXCEPTION 'audit history must survive tenant deletion'; END IF;
  IF (SELECT count(*) FROM public.customers WHERE tenant_id = 'a1000000-0000-4000-8000-0000000000a1') <> 2 THEN RAISE EXCEPTION 'tenant A data must be untouched'; END IF;
END $$;

-- 5) The last-active-admin guard still works for ordinary deletions.
DO $$
DECLARE blocked BOOLEAN := FALSE;
BEGIN
  DELETE FROM public.tenant_memberships WHERE user_id = 'a0000000-0000-4000-8000-0000000000a2';  -- receptionist: fine
  BEGIN
    DELETE FROM public.tenant_memberships WHERE user_id = 'a0000000-0000-4000-8000-0000000000a1';  -- sole admin
  EXCEPTION WHEN check_violation THEN blocked := TRUE;
  END;
  IF NOT blocked THEN RAISE EXCEPTION 'last active admin must stay protected'; END IF;
END $$;

ROLLBACK;
