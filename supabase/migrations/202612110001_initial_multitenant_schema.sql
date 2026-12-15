-- Initial shared-schema model for the MVP. Tenant scoping is enforced by
-- composite foreign keys and the policies in the following migration.

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;

CREATE TYPE public.platform_role AS ENUM (
  'PLATFORM_OWNER',
  'PLATFORM_SUPPORT',
  'PLATFORM_AGENT'
);

CREATE TYPE public.tenant_role AS ENUM (
  'TENANT_ADMIN',
  'MANAGER',
  'RECEPTIONIST',
  'PROFESSIONAL',
  'DRIVER'
);

CREATE TYPE public.appointment_status AS ENUM (
  'PENDING_CONFIRMATION',
  'CONFIRMED',
  'IN_PROGRESS',
  'COMPLETED',
  'CANCELED',
  'NO_SHOW'
);

CREATE TYPE public.pickup_status AS ENUM (
  'SCHEDULED',
  'EN_ROUTE_PICKUP',
  'PICKED_UP',
  'AT_SHOP',
  'EN_ROUTE_DELIVERY',
  'DELIVERED',
  'CANCELED'
);

CREATE TYPE public.conversation_mode AS ENUM (
  'AI_ACTIVE',
  'HUMAN_HANDOFF',
  'CLOSED'
);

CREATE TYPE public.kb_status AS ENUM ('DRAFT', 'APPROVED', 'ARCHIVED');

CREATE TABLE public.platform_users (
  user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
  role public.platform_role NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE public.tenants (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  slug TEXT UNIQUE NOT NULL,
  timezone TEXT NOT NULL DEFAULT 'America/Sao_Paulo',
  vertical_type TEXT NOT NULL DEFAULT 'PETSHOP',
  enabled_modules JSONB NOT NULL DEFAULT '{"pets": true, "pickup_delivery": true}'::jsonb,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT tenants_vertical_type_not_blank CHECK (length(btrim(vertical_type)) > 0),
  CONSTRAINT tenants_enabled_modules_object CHECK (jsonb_typeof(enabled_modules) = 'object')
);

CREATE TABLE public.tenant_memberships (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  role public.tenant_role NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT tenant_memberships_tenant_user_unique UNIQUE (tenant_id, user_id),
  CONSTRAINT tenant_memberships_tenant_id_id_unique UNIQUE (tenant_id, id)
);

CREATE TABLE public.customers (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  full_name TEXT NOT NULL,
  phone_e164 TEXT NOT NULL,
  lgpd_consent_at TIMESTAMPTZ,
  notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT customers_tenant_id_id_unique UNIQUE (tenant_id, id),
  CONSTRAINT customers_tenant_phone_unique UNIQUE (tenant_id, phone_e164)
);

CREATE TABLE public.pets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  customer_id UUID NOT NULL,
  name TEXT NOT NULL,
  species TEXT NOT NULL,
  breed TEXT,
  size TEXT,
  medical_or_behavior_notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT pets_tenant_id_id_unique UNIQUE (tenant_id, id),
  CONSTRAINT pets_tenant_customer_fk FOREIGN KEY (tenant_id, customer_id)
    REFERENCES public.customers (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE public.services (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  description TEXT,
  duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
  price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT services_tenant_id_id_unique UNIQUE (tenant_id, id)
);

CREATE TABLE public.professionals (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
  display_name TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT professionals_tenant_id_id_unique UNIQUE (tenant_id, id)
);

CREATE TABLE public.appointments (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  customer_id UUID NOT NULL,
  pet_id UUID,
  service_id UUID NOT NULL,
  professional_id UUID,
  starts_at TIMESTAMPTZ NOT NULL,
  ends_at TIMESTAMPTZ NOT NULL,
  status public.appointment_status NOT NULL DEFAULT 'PENDING_CONFIRMATION',
  source TEXT NOT NULL DEFAULT 'MANUAL',
  requires_pickup BOOLEAN NOT NULL DEFAULT FALSE,
  notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT appointments_end_after_start CHECK (ends_at > starts_at),
  CONSTRAINT appointments_tenant_id_id_unique UNIQUE (tenant_id, id),
  CONSTRAINT appointments_tenant_customer_fk FOREIGN KEY (tenant_id, customer_id)
    REFERENCES public.customers (tenant_id, id),
  CONSTRAINT appointments_tenant_pet_fk FOREIGN KEY (tenant_id, pet_id)
    REFERENCES public.pets (tenant_id, id),
  CONSTRAINT appointments_tenant_service_fk FOREIGN KEY (tenant_id, service_id)
    REFERENCES public.services (tenant_id, id),
  CONSTRAINT appointments_tenant_professional_fk FOREIGN KEY (tenant_id, professional_id)
    REFERENCES public.professionals (tenant_id, id)
);

CREATE TABLE public.pickup_deliveries (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  appointment_id UUID NOT NULL,
  driver_user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
  address_line TEXT NOT NULL,
  status public.pickup_status NOT NULL DEFAULT 'SCHEDULED',
  notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT pickup_deliveries_tenant_appointment_unique UNIQUE (tenant_id, appointment_id),
  CONSTRAINT pickup_deliveries_tenant_appointment_fk FOREIGN KEY (tenant_id, appointment_id)
    REFERENCES public.appointments (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE public.knowledge_base_entries (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  category TEXT NOT NULL,
  question_or_topic TEXT NOT NULL,
  answer_or_rule TEXT NOT NULL,
  status public.kb_status NOT NULL DEFAULT 'DRAFT',
  approved_by UUID REFERENCES auth.users(id) ON DELETE SET NULL,
  approved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT knowledge_base_entries_tenant_id_id_unique UNIQUE (tenant_id, id)
);

CREATE TABLE public.whatsapp_channels (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  provider TEXT NOT NULL DEFAULT 'EVOLUTION_API',
  instance_name TEXT UNIQUE NOT NULL,
  webhook_secret_hash TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT whatsapp_channels_tenant_id_id_unique UNIQUE (tenant_id, id)
);

CREATE TABLE public.conversations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL,
  customer_id UUID,
  remote_phone_e164 TEXT NOT NULL,
  mode public.conversation_mode NOT NULL DEFAULT 'AI_ACTIVE',
  assigned_user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT conversations_tenant_id_id_unique UNIQUE (tenant_id, id),
  CONSTRAINT conversations_tenant_channel_fk FOREIGN KEY (tenant_id, channel_id)
    REFERENCES public.whatsapp_channels (tenant_id, id),
  CONSTRAINT conversations_tenant_customer_fk FOREIGN KEY (tenant_id, customer_id)
    REFERENCES public.customers (tenant_id, id)
);

CREATE TABLE public.messages (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
  conversation_id UUID NOT NULL,
  external_message_id TEXT,
  direction TEXT NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND')),
  sender_type TEXT NOT NULL CHECK (sender_type IN ('CUSTOMER', 'AI_AGENT', 'HUMAN_AGENT', 'SYSTEM')),
  content TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT messages_tenant_conversation_external_unique UNIQUE (tenant_id, conversation_id, external_message_id),
  CONSTRAINT messages_tenant_conversation_fk FOREIGN KEY (tenant_id, conversation_id)
    REFERENCES public.conversations (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE public.audit_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID REFERENCES public.tenants(id),
  actor_user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
  actor_type TEXT NOT NULL,
  action TEXT NOT NULL,
  resource_type TEXT NOT NULL,
  resource_id UUID,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$;

CREATE TRIGGER platform_users_set_updated_at BEFORE UPDATE ON public.platform_users
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER tenants_set_updated_at BEFORE UPDATE ON public.tenants
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER tenant_memberships_set_updated_at BEFORE UPDATE ON public.tenant_memberships
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER customers_set_updated_at BEFORE UPDATE ON public.customers
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER pets_set_updated_at BEFORE UPDATE ON public.pets
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER services_set_updated_at BEFORE UPDATE ON public.services
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER professionals_set_updated_at BEFORE UPDATE ON public.professionals
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER appointments_set_updated_at BEFORE UPDATE ON public.appointments
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER pickup_deliveries_set_updated_at BEFORE UPDATE ON public.pickup_deliveries
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER knowledge_base_entries_set_updated_at BEFORE UPDATE ON public.knowledge_base_entries
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER whatsapp_channels_set_updated_at BEFORE UPDATE ON public.whatsapp_channels
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER conversations_set_updated_at BEFORE UPDATE ON public.conversations
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER messages_set_updated_at BEFORE UPDATE ON public.messages
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE INDEX tenant_memberships_user_active_idx ON public.tenant_memberships (user_id, tenant_id) WHERE is_active;
CREATE INDEX customers_tenant_full_name_idx ON public.customers (tenant_id, full_name);
CREATE INDEX pets_tenant_customer_idx ON public.pets (tenant_id, customer_id);
CREATE INDEX services_tenant_active_idx ON public.services (tenant_id, is_active);
CREATE INDEX professionals_tenant_user_idx ON public.professionals (tenant_id, user_id);
CREATE UNIQUE INDEX professionals_tenant_user_unique_idx
  ON public.professionals (tenant_id, user_id) WHERE user_id IS NOT NULL;
CREATE INDEX appointments_tenant_starts_at_idx ON public.appointments (tenant_id, starts_at);
CREATE INDEX appointments_tenant_customer_idx ON public.appointments (tenant_id, customer_id);
CREATE INDEX appointments_tenant_pet_idx ON public.appointments (tenant_id, pet_id);
CREATE INDEX appointments_tenant_service_idx ON public.appointments (tenant_id, service_id);
CREATE INDEX appointments_tenant_professional_idx ON public.appointments (tenant_id, professional_id);
CREATE INDEX pickup_deliveries_tenant_driver_status_idx ON public.pickup_deliveries (tenant_id, driver_user_id, status);
CREATE INDEX knowledge_base_entries_tenant_status_idx ON public.knowledge_base_entries (tenant_id, status);
CREATE INDEX conversations_tenant_remote_phone_idx ON public.conversations (tenant_id, remote_phone_e164);
CREATE INDEX messages_tenant_conversation_created_idx ON public.messages (tenant_id, conversation_id, created_at);
CREATE INDEX audit_logs_tenant_created_idx ON public.audit_logs (tenant_id, created_at DESC);
