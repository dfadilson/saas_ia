-- Run against a local Supabase database as postgres after applying migrations.
-- All fixture data is synthetic and the transaction is rolled back at the end.
BEGIN;

INSERT INTO auth.users (
  id, aud, role, email, encrypted_password, email_confirmed_at,
  raw_app_meta_data, raw_user_meta_data, created_at, updated_at
)
VALUES
  ('a0000000-0000-4000-8000-000000000001', 'authenticated', 'authenticated', 'rls-a@example.invalid', '', now(), '{}'::jsonb, '{}'::jsonb, now(), now()),
  ('b0000000-0000-4000-8000-000000000001', 'authenticated', 'authenticated', 'rls-b@example.invalid', '', now(), '{}'::jsonb, '{}'::jsonb, now(), now()),
  ('a0000000-0000-4000-8000-000000000002', 'authenticated', 'authenticated', 'driver-a@example.invalid', '', now(), '{}'::jsonb, '{}'::jsonb, now(), now()),
  ('b0000000-0000-4000-8000-000000000002', 'authenticated', 'authenticated', 'driver-b@example.invalid', '', now(), '{}'::jsonb, '{}'::jsonb, now(), now()),
  ('c0000000-0000-4000-8000-000000000001', 'authenticated', 'authenticated', 'platform-owner@example.invalid', '', now(), '{}'::jsonb, '{}'::jsonb, now(), now())
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.platform_users (user_id, role, is_active)
VALUES ('c0000000-0000-4000-8000-000000000001', 'PLATFORM_OWNER', TRUE)
ON CONFLICT (user_id) DO NOTHING;

INSERT INTO public.platform_leads (id, contact_name, business_name, email, phone_e164, city_state, establishment_type, employee_count)
VALUES ('cc000000-0000-4000-8000-000000000001', 'Lead Sintético', 'Negócio Sintético', 'lead@example.invalid', '+5511999990000', 'São Paulo/SP', 'PETSHOP', '1');

INSERT INTO public.tenants (id, name, slug)
VALUES
  ('a1000000-0000-4000-8000-000000000001', 'Pet Shop A', 'rls-petshop-a'),
  ('b1000000-0000-4000-8000-000000000001', 'Pet Shop B', 'rls-petshop-b')
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.tenants (id, name, slug, vertical_type, enabled_modules)
VALUES ('c1000000-0000-4000-8000-000000000001', 'Barbearia C', 'rls-barbearia-c', 'BARBEARIA', '{"pets":false,"pickup_delivery":false,"instagram":false}'::jsonb)
ON CONFLICT (id) DO NOTHING;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.tenant_breeds WHERE tenant_id = 'c1000000-0000-4000-8000-000000000001') THEN
    RAISE EXCEPTION 'Barbershop tenant unexpectedly received pet breed seed data';
  END IF;
END;
$$;

INSERT INTO public.tenant_memberships (id, tenant_id, user_id, role)
VALUES
  ('a2000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'RECEPTIONIST'),
  ('b2000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'b0000000-0000-4000-8000-000000000001', 'RECEPTIONIST'),
  ('a2000000-0000-4000-8000-000000000002', 'a1000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000002', 'DRIVER'),
  ('b2000000-0000-4000-8000-000000000002', 'b1000000-0000-4000-8000-000000000001', 'b0000000-0000-4000-8000-000000000002', 'DRIVER')
ON CONFLICT (tenant_id, user_id) DO NOTHING;

INSERT INTO public.customers (id, tenant_id, full_name, phone_e164)
VALUES
  ('a3000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'Cliente Sintético A', '+5511999990001'),
  ('b3000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'Cliente Sintético B', '+5511999990002');

INSERT INTO public.pets (id, tenant_id, customer_id, name, species)
VALUES
  ('a4000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'a3000000-0000-4000-8000-000000000001', 'Pet Sintético A', 'cão'),
  ('b4000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'b3000000-0000-4000-8000-000000000001', 'Pet Sintético B', 'gato');

INSERT INTO public.services (id, tenant_id, name, duration_minutes, price_cents)
VALUES
  ('a5000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'Banho sintético A', 60, 5000),
  ('b5000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'Banho sintético B', 60, 6000);

INSERT INTO public.service_variants (tenant_id, service_id, pet_size, price, duration_minutes)
VALUES
  ('a1000000-0000-4000-8000-000000000001', 'a5000000-0000-4000-8000-000000000001', 'SMALL', 55.00, 45),
  ('b1000000-0000-4000-8000-000000000001', 'b5000000-0000-4000-8000-000000000001', 'SMALL', 65.00, 50);

DO $$
DECLARE
  v_a_breed UUID;
  v_b_breed UUID;
BEGIN
  SELECT id INTO v_a_breed FROM public.tenant_breeds
    WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001' AND name = 'Shih Tzu';
  SELECT id INTO v_b_breed FROM public.tenant_breeds
    WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001' AND name = 'Shih Tzu';
  IF v_a_breed IS NULL OR v_b_breed IS NULL THEN RAISE EXCEPTION 'Default breed seed did not run'; END IF;
  INSERT INTO public.breed_service_rules (tenant_id, breed_id, service_id, custom_duration_minutes, notes_for_ai)
    VALUES ('a1000000-0000-4000-8000-000000000001', v_a_breed,
      'a5000000-0000-4000-8000-000000000001', 90, 'Pelagem longa');
  BEGIN
    INSERT INTO public.service_variants (tenant_id, service_id, pet_size, price, duration_minutes)
      VALUES ('a1000000-0000-4000-8000-000000000001',
        'b5000000-0000-4000-8000-000000000001', 'MEDIUM', 70.00, 60);
    RAISE EXCEPTION 'Cross-tenant service variant unexpectedly succeeded';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO public.breed_service_rules (tenant_id, breed_id, service_id, custom_duration_minutes)
      VALUES ('a1000000-0000-4000-8000-000000000001', v_b_breed,
        'a5000000-0000-4000-8000-000000000001', 90);
    RAISE EXCEPTION 'Cross-tenant breed rule unexpectedly succeeded';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
END;
$$;

INSERT INTO public.tenant_business_hours (id, tenant_id, weekday, opens_at, closes_at)
VALUES
  ('a5100000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 1, '09:00', '17:00'),
  ('b5100000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 1, '09:00', '17:00');

INSERT INTO public.professionals (id, tenant_id, display_name)
VALUES
  ('a6000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'Profissional Sintético A'),
  ('b6000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'Profissional Sintético B');

INSERT INTO public.appointments (
  id, tenant_id, customer_id, pet_id, service_id, professional_id,
  starts_at, ends_at, status
)
VALUES
  ('a7000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'a3000000-0000-4000-8000-000000000001', 'a4000000-0000-4000-8000-000000000001', 'a5000000-0000-4000-8000-000000000001', 'a6000000-0000-4000-8000-000000000001', now() + interval '1 day', now() + interval '2 days', 'CONFIRMED'),
  ('b7000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'b3000000-0000-4000-8000-000000000001', 'b4000000-0000-4000-8000-000000000001', 'b5000000-0000-4000-8000-000000000001', 'b6000000-0000-4000-8000-000000000001', now() + interval '1 day', now() + interval '2 days', 'CONFIRMED');

-- Canceled/no-show and unassigned appointments must not participate in the
-- per-professional exclusion rule.
INSERT INTO public.appointments (
  id, tenant_id, customer_id, pet_id, service_id, professional_id,
  starts_at, ends_at, status
)
VALUES
  ('a7000000-0000-4000-8000-000000000002', 'a1000000-0000-4000-8000-000000000001', 'a3000000-0000-4000-8000-000000000001', 'a4000000-0000-4000-8000-000000000001', 'a5000000-0000-4000-8000-000000000001', 'a6000000-0000-4000-8000-000000000001', now() + interval '1 day 1 hour', now() + interval '1 day 2 hours', 'CANCELED'),
  ('a7000000-0000-4000-8000-000000000003', 'a1000000-0000-4000-8000-000000000001', 'a3000000-0000-4000-8000-000000000001', 'a4000000-0000-4000-8000-000000000001', 'a5000000-0000-4000-8000-000000000001', 'a6000000-0000-4000-8000-000000000001', now() + interval '1 day 1 hour', now() + interval '1 day 2 hours', 'NO_SHOW'),
  ('a7000000-0000-4000-8000-000000000004', 'a1000000-0000-4000-8000-000000000001', 'a3000000-0000-4000-8000-000000000001', 'a4000000-0000-4000-8000-000000000001', 'a5000000-0000-4000-8000-000000000001', NULL, now() + interval '1 day 1 hour', now() + interval '1 day 2 hours', 'CONFIRMED');

DO $$
BEGIN
  BEGIN
    INSERT INTO public.appointments (
      tenant_id, customer_id, pet_id, service_id, professional_id,
      starts_at, ends_at, status
    ) VALUES (
      'a1000000-0000-4000-8000-000000000001',
      'a3000000-0000-4000-8000-000000000001',
      'a4000000-0000-4000-8000-000000000001',
      'a5000000-0000-4000-8000-000000000001',
      'a6000000-0000-4000-8000-000000000001',
      now() + interval '1 day 1 hour', now() + interval '1 day 2 hours', 'CONFIRMED'
    );
    RAISE EXCEPTION 'Overlapping professional booking unexpectedly succeeded';
  EXCEPTION WHEN exclusion_violation THEN NULL;
  END;
END;
$$;

INSERT INTO public.pickup_deliveries (
  id, tenant_id, appointment_id, driver_user_id, address_line, status
)
VALUES
  ('a8000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'a7000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000002', 'Endereço sintético A', 'SCHEDULED'),
  ('b8000000-0000-4000-8000-000000000001', 'b1000000-0000-4000-8000-000000000001', 'b7000000-0000-4000-8000-000000000001', 'b0000000-0000-4000-8000-000000000002', 'Endereço sintético B', 'SCHEDULED');

INSERT INTO public.whatsapp_channels (
  id, tenant_id, instance_name, webhook_secret_hash
)
VALUES
  ('a9000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001', 'synthetic-instance-a', 'synthetic-hash-not-a-credential');

INSERT INTO public.audit_logs (
  id, tenant_id, actor_user_id, actor_type, action, resource_type, resource_id, metadata
)
VALUES (
  'aa000000-0000-4000-8000-000000000001',
  'a1000000-0000-4000-8000-000000000001',
  'a0000000-0000-4000-8000-000000000001',
  'USER', 'TEST_FIXTURE', 'customer', 'a3000000-0000-4000-8000-000000000001', '{"synthetic": true}'::jsonb
);

-- Assert schema defaults for modular vertical support. PETSHOP remains the
-- product scope; backend validation must require pet_id for PETSHOP bookings.
DO $$
DECLARE
  v_vertical TEXT;
  v_modules JSONB;
  v_pet_nullable TEXT;
BEGIN
  SELECT vertical_type, enabled_modules INTO v_vertical, v_modules
  FROM public.tenants WHERE id = 'a1000000-0000-4000-8000-000000000001';
  IF v_vertical <> 'PETSHOP' OR v_modules <> '{"pets": true, "pickup_delivery": true, "instagram": false}'::jsonb THEN
    RAISE EXCEPTION 'Tenant modular defaults do not match the MVP defaults';
  END IF;
  SELECT is_nullable INTO v_pet_nullable
  FROM information_schema.columns
  WHERE table_schema = 'public' AND table_name = 'appointments' AND column_name = 'pet_id';
  IF v_pet_nullable <> 'YES' THEN
    RAISE EXCEPTION 'appointments.pet_id must be nullable for shared vertical support';
  END IF;
END;
$$;

SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims', '{"sub":"a0000000-0000-4000-8000-000000000001","role":"authenticated"}', TRUE);
SELECT set_config('request.jwt.claim.sub', 'a0000000-0000-4000-8000-000000000001', TRUE);

DO $$
DECLARE
  v_count INTEGER;
BEGIN
  SELECT count(*) INTO v_count FROM public.customers WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001';
  IF v_count <> 1 THEN RAISE EXCEPTION 'Tenant A should read its own customer'; END IF;
  SELECT count(*) INTO v_count FROM public.customers WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001';
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant A must not read tenant B customer'; END IF;
  SELECT count(*) INTO v_count FROM public.platform_leads;
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant users must not read platform leads'; END IF;
  UPDATE public.platform_leads SET status = 'DISMISSED' WHERE id = 'cc000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant users must not update platform leads'; END IF;

  SELECT count(*) INTO v_count FROM public.service_variants WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001';
  IF v_count <> 1 THEN RAISE EXCEPTION 'Tenant A should read its own service variant'; END IF;
  SELECT count(*) INTO v_count FROM public.service_variants WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001';
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant A must not read tenant B service variant'; END IF;
  SELECT count(*) INTO v_count FROM public.tenant_breeds WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001';
  IF v_count < 20 THEN RAISE EXCEPTION 'Tenant A should have the seeded breed guide'; END IF;
  SELECT count(*) INTO v_count FROM public.tenant_breeds WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001';
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant A must not read tenant B breed guide'; END IF;
  SELECT count(*) INTO v_count FROM public.breed_service_rules WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001';
  IF v_count <> 1 THEN RAISE EXCEPTION 'Tenant A should read its own breed service rule'; END IF;
  SELECT count(*) INTO v_count FROM public.breed_service_rules WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001';
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant A must not read tenant B breed service rule'; END IF;

  UPDATE public.customers SET full_name = 'Tentativa cruzada'
  WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant A must not update tenant B customer'; END IF;

  BEGIN
    INSERT INTO public.customers (tenant_id, full_name, phone_e164)
    VALUES ('b1000000-0000-4000-8000-000000000001', 'Tentativa cruzada', '+5511999990099');
    RAISE EXCEPTION 'Cross-tenant customer insert unexpectedly succeeded';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;

  BEGIN
    INSERT INTO public.appointments (
      tenant_id, customer_id, pet_id, service_id, professional_id, starts_at, ends_at
    ) VALUES (
      'a1000000-0000-4000-8000-000000000001',
      'a3000000-0000-4000-8000-000000000001',
      'b4000000-0000-4000-8000-000000000001',
      'a5000000-0000-4000-8000-000000000001',
      'a6000000-0000-4000-8000-000000000001',
      now() + interval '3 days', now() + interval '3 days 1 hour'
    );
    RAISE EXCEPTION 'Appointment with cross-tenant pet unexpectedly succeeded';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;

  SELECT count(*) INTO v_count FROM public.tenant_business_hours
  WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001';
  IF v_count <> 1 THEN RAISE EXCEPTION 'Tenant A should read its own business hours'; END IF;
  SELECT count(*) INTO v_count FROM public.tenant_business_hours
  WHERE tenant_id = 'b1000000-0000-4000-8000-000000000001';
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant A must not read tenant B business hours'; END IF;

  BEGIN
    INSERT INTO public.tenant_business_hours (tenant_id, weekday, opens_at, closes_at)
    VALUES ('a1000000-0000-4000-8000-000000000001', 2, '09:00', '17:00');
    RAISE EXCEPTION 'Receptionist unexpectedly changed business hours';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;

  BEGIN
    EXECUTE 'SELECT webhook_secret_hash FROM public.whatsapp_channels LIMIT 1';
    RAISE EXCEPTION 'Authenticated user unexpectedly read webhook_secret_hash';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;

  BEGIN
    UPDATE public.audit_logs SET action = 'ALTERED'
    WHERE id = 'aa000000-0000-4000-8000-000000000001';
    RAISE EXCEPTION 'Audit log update unexpectedly succeeded';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;

  BEGIN
    DELETE FROM public.audit_logs WHERE id = 'aa000000-0000-4000-8000-000000000001';
    RAISE EXCEPTION 'Audit log delete unexpectedly succeeded';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;

  BEGIN
    INSERT INTO public.audit_logs (tenant_id, actor_user_id, actor_type, action, resource_type)
    VALUES (
      'a1000000-0000-4000-8000-000000000001',
      'a0000000-0000-4000-8000-000000000001',
      'USER', 'CLIENT_FORGED_EVENT', 'customer'
    );
    RAISE EXCEPTION 'Authenticated user unexpectedly inserted an audit event directly';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
END;
$$;

RESET ROLE;
SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims', '{"sub":"c0000000-0000-4000-8000-000000000001","role":"authenticated","aal":"aal2"}', TRUE);
SELECT set_config('request.jwt.claim.sub', 'c0000000-0000-4000-8000-000000000001', TRUE);
DO $$
DECLARE v_count INTEGER;
BEGIN
  SELECT count(*) INTO v_count FROM public.platform_leads WHERE id = 'cc000000-0000-4000-8000-000000000001';
  IF v_count <> 1 THEN RAISE EXCEPTION 'AAL2 platform owner should read platform leads'; END IF;
  UPDATE public.platform_leads SET status = 'CONTACTED' WHERE id = 'cc000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 1 THEN RAISE EXCEPTION 'AAL2 platform owner should update lead status'; END IF;
END;
$$;
RESET ROLE;
SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims', '{"sub":"a0000000-0000-4000-8000-000000000002","role":"authenticated"}', TRUE);
SELECT set_config('request.jwt.claim.sub', 'a0000000-0000-4000-8000-000000000002', TRUE);

DO $$
DECLARE
  v_count INTEGER;
BEGIN
  SELECT count(*) INTO v_count FROM public.pickup_deliveries;
  IF v_count <> 1 THEN RAISE EXCEPTION 'Driver should see only their assigned delivery'; END IF;

  UPDATE public.pickup_deliveries SET status = 'EN_ROUTE_PICKUP'
  WHERE id = 'a8000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 1 THEN RAISE EXCEPTION 'Driver should update status of assigned delivery'; END IF;

  BEGIN
    UPDATE public.pickup_deliveries
    SET driver_user_id = 'b0000000-0000-4000-8000-000000000002'
    WHERE id = 'a8000000-0000-4000-8000-000000000001';
    RAISE EXCEPTION 'Driver unexpectedly reassigned a delivery';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
END;
$$;

RESET ROLE;

-- Tenant administrator mutations require aal2 in RLS as well as FastAPI.
UPDATE public.tenant_memberships SET role = 'TENANT_ADMIN'
WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
  AND user_id = 'a0000000-0000-4000-8000-000000000001';
SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims', '{"sub":"a0000000-0000-4000-8000-000000000001","role":"authenticated","aal":"aal1"}', TRUE);
SELECT set_config('request.jwt.claim.sub', 'a0000000-0000-4000-8000-000000000001', TRUE);
DO $$
DECLARE v_count INTEGER;
BEGIN
  UPDATE public.services SET name = 'AAL1 deve falhar'
  WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
    AND id = 'a5000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant admin without aal2 unexpectedly updated a service'; END IF;
  UPDATE public.tenants SET name = 'AAL1 deve falhar'
  WHERE id = 'a1000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant admin without aal2 unexpectedly updated tenant settings'; END IF;
  UPDATE public.tenant_memberships SET is_active = FALSE
  WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
    AND user_id = 'a0000000-0000-4000-8000-000000000001';
  GET DIAGNOSTICS v_count = ROW_COUNT;
  IF v_count <> 0 THEN RAISE EXCEPTION 'Tenant admin without aal2 unexpectedly updated membership'; END IF;
END;
$$;
RESET ROLE;

SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims', '{"sub":"a0000000-0000-4000-8000-000000000001","role":"authenticated","aal":"aal2"}', TRUE);
SELECT set_config('request.jwt.claim.sub', 'a0000000-0000-4000-8000-000000000001', TRUE);
INSERT INTO public.service_variants (tenant_id, service_id, pet_size, price, duration_minutes)
VALUES ('a1000000-0000-4000-8000-000000000001', 'a5000000-0000-4000-8000-000000000001', 'GIANT', 95.00, 120);
RESET ROLE;
-- Promote the second member before demoting the first so the last-active-admin
-- guard never observes a tenant without an active administrator.
UPDATE public.tenant_memberships SET role = 'TENANT_ADMIN'
WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
  AND user_id = 'a0000000-0000-4000-8000-000000000002';
UPDATE public.tenant_memberships SET role = 'RECEPTIONIST'
WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
  AND user_id = 'a0000000-0000-4000-8000-000000000001';

-- Also exercise the immutability trigger directly as the migration owner,
-- bypassing API-role grants and RLS so these checks prove the trigger itself.
DO $$
BEGIN
  UPDATE public.tenant_memberships SET role = 'TENANT_ADMIN'
  WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
    AND user_id = 'a0000000-0000-4000-8000-000000000002';
  DELETE FROM public.tenant_memberships
  WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
    AND user_id = 'a0000000-0000-4000-8000-000000000001';
  BEGIN
    DELETE FROM public.tenant_memberships
    WHERE tenant_id = 'a1000000-0000-4000-8000-000000000001'
      AND user_id = 'a0000000-0000-4000-8000-000000000002';
    RAISE EXCEPTION 'Last active tenant administrator unexpectedly removed';
  EXCEPTION WHEN check_violation THEN NULL;
  END;

  BEGIN
    UPDATE public.audit_logs SET action = 'ALTERED_BY_OWNER'
    WHERE id = 'aa000000-0000-4000-8000-000000000001';
    RAISE EXCEPTION 'Audit log trigger did not reject owner update';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;

  BEGIN
    DELETE FROM public.audit_logs
    WHERE id = 'aa000000-0000-4000-8000-000000000001';
    RAISE EXCEPTION 'Audit log trigger did not reject owner delete';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
END;
$$;

ROLLBACK;
