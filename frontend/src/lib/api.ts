"use client";

import { isAuthRetryableFetchError } from "@supabase/supabase-js";
import { createClient } from "@/lib/supabase/client";

export type TenantMembership = {
  tenant_id: string;
  tenant_name: string;
  timezone: string;
  role: string;
  vertical_type: string;
  enabled_modules: Record<string, boolean>;
  via_platform?: boolean;
};

export type TenantMember = {
  id: string;
  tenant_id: string;
  user_id: string;
  role: "TENANT_ADMIN" | "MANAGER" | "RECEPTIONIST" | "PROFESSIONAL" | "DRIVER";
  is_active: boolean;
  email: string | null;
  professional?: { id: string; display_name: string; is_active: boolean } | null;
};
export type PlatformTenant = { id: string; name: string; slug: string; vertical_type: "PETSHOP" | "BARBEARIA"; enabled_modules: Record<string, boolean>; is_active: boolean; created_at: string };
export type PlatformLead = { id: string; contact_name: string; business_name: string; email: string; phone_e164: string; city_state: string; establishment_type: string; employee_count: string; interests: string[]; notes: string | null; status: "NEW" | "CONTACTED" | "QUALIFIED" | "DISMISSED"; created_at: string };
export type VisitTotals = { visits: number; uniques: number };
export type SiteVisitSource = { site: "zuxoia" | "cliente"; source: string; campaign: string } & VisitTotals;
export type SiteVisitsSummary = {
  today: string;
  sites: Record<"zuxoia" | "cliente", { today: VisitTotals; last_7_days: VisitTotals; last_30_days: VisitTotals }>;
  daily: { day: string; zuxoia_visits: number; zuxoia_uniques: number; cliente_visits: number; cliente_uniques: number }[];
  sources: Record<"today" | "last_7_days" | "last_30_days", SiteVisitSource[]>;
};
export type AiUsageCounts = { calls: number; input_tokens: number; output_tokens: number; total_tokens: number; errors: number; cost_brl: number };
export type AiUsageSummary = {
  today: string;
  pricing: { input_usd_per_million: number; output_usd_per_million: number; usd_brl_rate: number };
  totals: Record<"today" | "last_7_days" | "last_30_days", AiUsageCounts>;
  daily: { day: string; calls: number; total_tokens: number; errors: number; cost_brl: number }[];
  tenants: ({ tenant_id: string; name: string; calls_by_kind: Record<"chat" | "audio" | "image", number> } & AiUsageCounts)[];
  last_error: { at: string; code: string | null } | null;
};
export type PlatformMonitoring = { api_status: string; database: { connected: boolean; latency_ms: number | null }; active_tenants: number | null; whatsapp_channels: number | null; pending_leads: number | null; ai_errors_today?: number | null; app_env?: string };

export type Me = { user_id: string; platform_roles: string[]; tenant_memberships: TenantMembership[] };
export type Service = { id: string; tenant_id: string; name: string; description: string | null; duration_minutes: number; price_cents: number; is_active: boolean; variants?: ServiceVariant[] };
export type Customer = { id: string; tenant_id: string; full_name: string; phone_e164: string; notes: string | null; address_line?: string | null };
export type Pet = { id: string; tenant_id: string; customer_id: string; name: string; species: string; breed: string | null; breed_id: string | null; size: string | null };
export type ServiceVariant = { id: string; tenant_id: string; service_id: string; pet_size: string; price: string | number; duration_minutes: number; is_active: boolean };
export type TenantBreed = { id: string; tenant_id: string; name: string; species: string; default_size: string; coat_type: string; notes: string | null; is_active: boolean };
export type BreedServiceRule = { id: string; tenant_id: string; breed_id: string; service_id: string; custom_duration_minutes: number | null; custom_price: string | number | null; notes_for_ai: string | null; is_applicable?: boolean };
export type Appointment = { id: string; tenant_id: string; customer_id: string; pet_id: string | null; service_id: string; professional_id: string | null; starts_at: string; ends_at: string; status: string; requires_pickup: boolean; notes?: string | null };
export type Conversation = { id: string; tenant_id: string; customer_id: string | null; pet_id: string | null; customer_name: string | null; customer_photo_url?: string | null; pet_name: string | null; remote_phone_e164: string; mode: "AI_ACTIVE" | "HUMAN_HANDOFF" | "CLOSED"; assigned_user_id: string | null; created_at: string; updated_at: string };
export type ChatMessage = { id: string; direction: "INBOUND" | "OUTBOUND"; sender_type: string; content: string; created_at: string };
export type KnowledgeEntry = { id: string; tenant_id: string; category: string; question_or_topic: string; answer_or_rule: string; status: "DRAFT" | "APPROVED" | "ARCHIVED"; approved_by: string | null; approved_at: string | null; created_at: string };
export type ReengagementItem = { customer_id: string; customer_name: string; phone_e164: string; pet_id: string | null; pet_name: string | null; last_service_at: string; days_since: number; suggested_message: string };
export type SupportTicket = { id: string; tenant_id: string; tenant_name?: string; created_by_email: string | null; title: string; description: string; status: "OPEN" | "IN_PROGRESS" | "RESOLVED"; created_at: string; updated_at: string };
export type PickupLeg = "BOTH" | "PICKUP_ONLY" | "DELIVERY_ONLY";
export type PickupDelivery = { id: string; tenant_id: string; appointment_id: string; driver_user_id: string | null; address_line: string; planned_pickup_at: string; planned_delivery_at: string; status: string; notes: string | null; created_at: string; leg?: PickupLeg; trip_group_id?: string | null };
export type Professional = { id: string; tenant_id: string; user_id: string | null; display_name: string; is_active: boolean };
export type TenantSettings = {
  ai_auto_resume_minutes: number | null; appointment_buffer_minutes: number; last_booking_lead_minutes: number;
  // Leva e traz prices in cents; null means no charge.
  pickup_price_cents: number | null; delivery_price_cents: number | null; pickup_delivery_price_cents: number | null;
  // true = pets of the same order are picked up and delivered together in one trip.
  pickup_group_together?: boolean;
};
export type BusinessHoursDay = { weekday: number; opens_at: string | null; closes_at: string | null; is_closed: boolean };
export type Availability = { professional_id: string | null; starts_at: string; ends_at: string };

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
const apiPrefix = apiBase.endsWith("/api/v1") ? apiBase : `${apiBase}/api/v1`;

function redirectToLogin() {
  if (typeof window !== "undefined") window.location.assign(new URL("/login", window.location.href).toString());
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const supabase = createClient();
  let refreshedAlready = false;
  let transientFailure = false;
  let token = (await supabase.auth.getSession()).data.session?.access_token;
  if (!token) {
    refreshedAlready = true;
    const first = await supabase.auth.refreshSession();
    token = first.data.session?.access_token;
    if (!token && isAuthRetryableFetchError(first.error)) transientFailure = true;
  }
  const send = (accessToken: string) => fetch(`${apiPrefix}${path}`, {
    ...init, cache: "no-store",
    headers: { Authorization: `Bearer ${accessToken}`, ...(init.body ? { "Content-Type": "application/json" } : {}), ...init.headers },
  });
  let response = token ? await send(token) : null;
  if ((!response || response.status === 401) && !refreshedAlready) {
    refreshedAlready = true;
    const refreshed = await supabase.auth.refreshSession();
    if (refreshed.data.session?.access_token) response = await send(refreshed.data.session.access_token);
    else if (isAuthRetryableFetchError(refreshed.error)) transientFailure = true;
  }
  if (transientFailure && (!response || response.status === 401)) {
    // No network or the auth server is briefly unreachable: keep the session and let the user retry.
    throw new ApiError(503, "Sem conexão com o servidor. Tente novamente em instantes.");
  }
  if (!response || response.status === 401) {
    // Local scope: end only this browser's session; a global sign-out would also log out every other device.
    await supabase.auth.signOut({ scope: "local" }); redirectToLogin();
    throw new ApiError(401, "Sua sessão expirou. Entre novamente.");
  }
  if (!response.ok) {
    let message = response.status === 403 ? "Acesso negado. Verifique sua permissão e, para ações administrativas, confirme o MFA TOTP." : "Não foi possível concluir a operação.";
    try {
      const body = (await response.json()) as { detail?: string | Array<{ msg?: string }> };
      if (typeof body.detail === "string") message = body.detail;
      if (Array.isArray(body.detail)) message = body.detail.map((item) => item.msg).filter(Boolean).join("; ") || message;
    } catch {
      // Keep a safe, user-facing fallback for non-JSON errors.
    }
    if (response.status === 403 && typeof window !== "undefined") window.dispatchEvent(new CustomEvent("portal:forbidden", { detail: message }));
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const tenantPath = (tenantId: string, resource: string) => `/tenants/${encodeURIComponent(tenantId)}/${resource}`;

export type WhatsAppChannelStatus = { configured: boolean; status: "DISCONNECTED" | "CONNECTING" | "CONNECTED"; is_active: boolean; updated_at: string | null; provider_reachable: boolean; send_paused?: boolean; send_paused_reason?: string | null; last_disconnect_at?: string | null; last_disconnect_reason?: string | null };
// Bloco U: proteção do número de WhatsApp (painel da plataforma).
export type GuardLimitName = "min_gap_ms" | "max_gap_ms" | "typing_ms_per_char" | "max_typing_ms" | "per_minute" | "per_hour" | "per_day" | "new_number_days" | "new_number_percent" | "batch_wait_ms" | "ai_replies_per_hour" | "ai_replies_per_day" | "reengagement_per_day" | "reengagement_min_gap_s" | "breaker_failures";
export type GuardLimits = Record<GuardLimitName, number>;
export type GuardTenant = { tenant_id: string; name: string | null; overrides: Partial<GuardLimits>; sent_24h: number; channel: { connection_status: string | null; is_active: boolean; send_paused: boolean; send_paused_reason: string | null; send_paused_at: string | null; last_disconnect_at: string | null; last_disconnect_reason: string | null; consecutive_send_failures: number; connected_since: string | null } | null };
export type GuardOverview = { defaults: GuardLimits; ranges: Record<GuardLimitName, { min: number; max: number; default: number }>; tenants: GuardTenant[] };
export type WhatsAppConnectResult = WhatsAppChannelStatus & { qr_code: string | null; pairing_code: string | null };

export const api = {
  publicLead: (payload: Record<string, unknown>) => fetch(`${apiPrefix}/public/leads`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }).then(async (response) => { if (!response.ok) throw new ApiError(response.status, response.status === 429 ? "Muitas solicitações. Aguarde alguns minutos." : "Não foi possível enviar seus dados."); return response.json(); }),
  me: () => request<Me>("/me"),
  platformTenants: () => request<PlatformTenant[]>("/platform/tenants"),
  setPlatformTenantActive: (tenantId: string, isActive: boolean) => request<PlatformTenant>(`/platform/tenants/${encodeURIComponent(tenantId)}`, { method: "PATCH", body: JSON.stringify({ is_active: isActive }) }),
  deletePlatformTenant: (tenantId: string, confirmSlug: string) => request<void>(`/platform/tenants/${encodeURIComponent(tenantId)}?confirm_slug=${encodeURIComponent(confirmSlug)}`, { method: "DELETE" }),
  createPlatformTenant: (payload: Record<string, unknown>) => request<Record<string, unknown>>("/platform/tenants", { method: "POST", body: JSON.stringify(payload) }),
  platformLeads: () => request<PlatformLead[]>("/platform/leads"),
  updatePlatformLead: (leadId: string, status: PlatformLead["status"]) => request<PlatformLead>(`/platform/leads/${encodeURIComponent(leadId)}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  platformSupportTickets: () => request<SupportTicket[]>("/platform/support-tickets"),
  updatePlatformSupportTicket: (ticketId: string, status: SupportTicket["status"]) => request<SupportTicket>(`/platform/support-tickets/${encodeURIComponent(ticketId)}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  supportTickets: (tenantId: string) => request<SupportTicket[]>(tenantPath(tenantId, "support-tickets")),
  createSupportTicket: (tenantId: string, payload: { title: string; description: string }) => request<SupportTicket>(tenantPath(tenantId, "support-tickets"), { method: "POST", body: JSON.stringify(payload) }),
  platformMonitoring: () => request<PlatformMonitoring>("/platform/monitoring"),
  platformSiteVisits: () => request<SiteVisitsSummary>("/platform/site-visits"),
  platformAiUsage: () => request<AiUsageSummary>("/platform/ai-usage"),
  platformGuard: () => request<GuardOverview>("/platform/whatsapp-guard"),
  updatePlatformGuardDefaults: (payload: Partial<GuardLimits>) => request<{ status: string }>("/platform/whatsapp-guard/defaults", { method: "PUT", body: JSON.stringify(payload) }),
  updatePlatformGuardTenant: (tenantId: string, payload: Partial<GuardLimits>) => request<{ status: string }>(`/platform/whatsapp-guard/tenants/${encodeURIComponent(tenantId)}`, { method: "PUT", body: JSON.stringify(payload) }),
  resumePlatformGuardTenant: (tenantId: string) => request<{ status: string }>(`/platform/whatsapp-guard/tenants/${encodeURIComponent(tenantId)}/resume`, { method: "POST" }),
  // Anonymous page-view beacon (no auth, no personal data). Failures are ignored on purpose.
  recordSiteVisit: (payload: { site: "zuxoia" | "cliente"; utm_source?: string; utm_campaign?: string; referrer_host?: string; is_new_visitor: boolean }) => fetch(`${apiPrefix}/public/visits`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), keepalive: true }).then(() => undefined, () => undefined),
  members: (tenantId: string) => request<TenantMember[]>(tenantPath(tenantId, "members")),
  createMember: (tenantId: string, payload: { username: string; password: string; display_name: string; role: TenantMember["role"] }) => request<TenantMember>(tenantPath(tenantId, "members"), { method: "POST", body: JSON.stringify(payload) }),
  resetMemberPassword: (tenantId: string, userId: string, password: string) => request<void>(`${tenantPath(tenantId, `members/${encodeURIComponent(userId)}/reset-password`)}`, { method: "POST", body: JSON.stringify({ password }) }),
  updateMember: (tenantId: string, userId: string, patch: Partial<Pick<TenantMember, "role" | "is_active">>) => request<TenantMember>(`${tenantPath(tenantId, "members")}/${encodeURIComponent(userId)}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteMember: (tenantId: string, userId: string) => request<void>(`${tenantPath(tenantId, "members")}/${encodeURIComponent(userId)}`, { method: "DELETE" }),
  appointments: (tenantId: string, date: string) => request<Appointment[]>(`${tenantPath(tenantId, "appointments")}?date=${encodeURIComponent(date)}`),
  updateAppointmentStatus: (tenantId: string, appointmentId: string, status: string) => request<Record<string, string>>(`${tenantPath(tenantId, `appointments/${encodeURIComponent(appointmentId)}/status`)}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  reengagement: (tenantId: string, days = 30) => request<ReengagementItem[]>(`${tenantPath(tenantId, "reengagement")}?days=${days}`),
  sendReengagement: (tenantId: string, customerId: string, text: string) => request<{ status: string }>(tenantPath(tenantId, "reengagement/send"), { method: "POST", body: JSON.stringify({ customer_id: customerId, text }) }),
  updateAppointment: (tenantId: string, appointmentId: string, payload: { starts_at?: string; professional_id?: string; notes?: string }) => request<Appointment>(tenantPath(tenantId, `appointments/${encodeURIComponent(appointmentId)}`), { method: "PATCH", body: JSON.stringify(payload) }),
  createAppointment: (tenantId: string, payload: Record<string, unknown>) => request<Appointment>(tenantPath(tenantId, "appointments"), { method: "POST", body: JSON.stringify(payload) }),
  services: (tenantId: string) => request<Service[]>(tenantPath(tenantId, "services")),
  createService: (tenantId: string, payload: Record<string, unknown>) => request<Service>(tenantPath(tenantId, "services"), { method: "POST", body: JSON.stringify(payload) }),
  updateService: (tenantId: string, serviceId: string, payload: Record<string, unknown>) => request<Service>(`${tenantPath(tenantId, `services/${encodeURIComponent(serviceId)}`)}`, { method: "PATCH", body: JSON.stringify(payload) }),
  setServiceStatus: (tenantId: string, serviceId: string, isActive: boolean) => request<{ id: string; is_active: boolean }>(`${tenantPath(tenantId, `services/${encodeURIComponent(serviceId)}/status`)}`, { method: "PATCH", body: JSON.stringify({ is_active: isActive }) }),
  serviceVariants: (tenantId: string, serviceId: string) => request<ServiceVariant[]>(`${tenantPath(tenantId, `services/${encodeURIComponent(serviceId)}/variants`)}`),
  createServiceVariant: (tenantId: string, serviceId: string, payload: Record<string, unknown>) => request<ServiceVariant>(`${tenantPath(tenantId, `services/${encodeURIComponent(serviceId)}/variants`)}`, { method: "POST", body: JSON.stringify(payload) }),
  setVariantStatus: (tenantId: string, serviceId: string, variantId: string, isActive: boolean) => request<{ id: string; is_active: boolean }>(`${tenantPath(tenantId, `services/${encodeURIComponent(serviceId)}/variants/${encodeURIComponent(variantId)}/status`)}`, { method: "PATCH", body: JSON.stringify({ is_active: isActive }) }),
  updateVariant: (tenantId: string, serviceId: string, variantId: string, payload: Record<string, unknown>) => request<ServiceVariant>(`${tenantPath(tenantId, `services/${encodeURIComponent(serviceId)}/variants/${encodeURIComponent(variantId)}`)}`, { method: "PATCH", body: JSON.stringify(payload) }),
  breeds: (tenantId: string) => request<TenantBreed[]>(tenantPath(tenantId, "breeds")),
  createBreed: (tenantId: string, payload: Record<string, unknown>) => request<TenantBreed>(tenantPath(tenantId, "breeds"), { method: "POST", body: JSON.stringify(payload) }),
  updateBreed: (tenantId: string, breedId: string, payload: Record<string, unknown>) => request<TenantBreed>(`${tenantPath(tenantId, `breeds/${encodeURIComponent(breedId)}`)}`, { method: "PATCH", body: JSON.stringify(payload) }),
  breedRules: (tenantId: string, breedId: string) => request<BreedServiceRule[]>(tenantPath(tenantId, `breeds/${encodeURIComponent(breedId)}/service-rules`)),
  allBreedRules: (tenantId: string) => request<BreedServiceRule[]>(tenantPath(tenantId, "breeds/service-rules")),
  breedServiceRules: (tenantId: string, serviceId: string) => request<BreedServiceRule[]>(`${tenantPath(tenantId, "breeds/service-rules")}?service_id=${encodeURIComponent(serviceId)}`),
  upsertBreedRule: (tenantId: string, breedId: string, payload: Record<string, unknown>) => request<BreedServiceRule>(`${tenantPath(tenantId, `breeds/${encodeURIComponent(breedId)}/service-rules`)}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteBreedRule: (tenantId: string, breedId: string, serviceId: string) => request<void>(`${tenantPath(tenantId, `breeds/${encodeURIComponent(breedId)}/service-rules/${encodeURIComponent(serviceId)}`)}`, { method: "DELETE" }),
  customers: (tenantId: string) => request<Customer[]>(tenantPath(tenantId, "customers")),
  createCustomer: (tenantId: string, payload: Record<string, unknown>) => request<Customer>(tenantPath(tenantId, "customers"), { method: "POST", body: JSON.stringify(payload) }),
  updateCustomerAddress: (tenantId: string, customerId: string, addressLine: string | null) => request<Customer>(tenantPath(tenantId, `customers/${encodeURIComponent(customerId)}`), { method: "PATCH", body: JSON.stringify({ address_line: addressLine }) }),
  pets: (tenantId: string) => request<Pet[]>(tenantPath(tenantId, "pets")),
  createPet: (tenantId: string, payload: Record<string, unknown>) => request<Pet>(tenantPath(tenantId, "pets"), { method: "POST", body: JSON.stringify(payload) }),
  availability: (tenantId: string, date: string, serviceId: string, petId?: string, excludeAppointmentId?: string) => request<Availability[]>(`${tenantPath(tenantId, "availability")}?date=${encodeURIComponent(date)}&service_id=${encodeURIComponent(serviceId)}${petId ? `&pet_id=${encodeURIComponent(petId)}` : ""}${excludeAppointmentId ? `&exclude_appointment_id=${encodeURIComponent(excludeAppointmentId)}` : ""}`),
  conversations: (tenantId: string, mode?: string) => request<Conversation[]>(`${tenantPath(tenantId, "conversations")}${mode ? `?mode=${encodeURIComponent(mode)}` : ""}`),
  messages: (tenantId: string, conversationId: string) => request<ChatMessage[]>(`${tenantPath(tenantId, `conversations/${encodeURIComponent(conversationId)}/messages`)}`),
  handoff: (tenantId: string, conversationId: string) => request<void>(`${tenantPath(tenantId, `conversations/${encodeURIComponent(conversationId)}/handoff`)}`, { method: "POST" }),
  resumeAi: (tenantId: string, conversationId: string) => request<void>(`${tenantPath(tenantId, `conversations/${encodeURIComponent(conversationId)}/resume-ai`)}`, { method: "POST" }),
  whatsappChannel: (tenantId: string) => request<WhatsAppChannelStatus>(tenantPath(tenantId, "whatsapp/channel")),
  connectWhatsapp: (tenantId: string) => request<WhatsAppConnectResult>(tenantPath(tenantId, "whatsapp/channel/connect"), { method: "POST" }),
  disconnectWhatsapp: (tenantId: string) => request<WhatsAppChannelStatus>(tenantPath(tenantId, "whatsapp/channel/disconnect"), { method: "POST" }),
  reply: (tenantId: string, conversationId: string, text: string) => request<{ status: string }>(`${tenantPath(tenantId, `conversations/${encodeURIComponent(conversationId)}/messages`)}`, { method: "POST", body: JSON.stringify({ text }) }),
  knowledge: (tenantId: string) => request<KnowledgeEntry[]>(tenantPath(tenantId, "knowledge-base")),
  createKnowledge: (tenantId: string, payload: Record<string, unknown>) => request<KnowledgeEntry>(tenantPath(tenantId, "knowledge-base"), { method: "POST", body: JSON.stringify(payload) }),
  approveKnowledge: (tenantId: string, entryId: string) => request<KnowledgeEntry>(`${tenantPath(tenantId, `knowledge-base/${encodeURIComponent(entryId)}/approve`)}`, { method: "POST", body: JSON.stringify({ status: "APPROVED" }) }),
  deleteAppointment: (tenantId: string, appointmentId: string) => request<void>(tenantPath(tenantId, `appointments/${encodeURIComponent(appointmentId)}`), { method: "DELETE" }),
  professionals: (tenantId: string) => request<Professional[]>(tenantPath(tenantId, "professionals")),
  businessHours: (tenantId: string) => request<BusinessHoursDay[]>(tenantPath(tenantId, "business-hours")),
  replaceBusinessHours: (tenantId: string, days: BusinessHoursDay[]) => request<void>(tenantPath(tenantId, "business-hours"), { method: "PUT", body: JSON.stringify({ days }) }),
  tenantSettings: (tenantId: string) => request<TenantSettings>(tenantPath(tenantId, "settings")),
  updateTenantSettings: (tenantId: string, payload: Partial<TenantSettings>) => request<TenantSettings>(tenantPath(tenantId, "settings"), { method: "PATCH", body: JSON.stringify(payload) }),
  pickups: (tenantId: string) => request<PickupDelivery[]>(tenantPath(tenantId, "pickup-deliveries")),
  updatePickup: (tenantId: string, pickupId: string, payload: { status?: string; driver_user_id?: string | null; address_line?: string; notes?: string }) => request<PickupDelivery>(tenantPath(tenantId, `pickup-deliveries/${encodeURIComponent(pickupId)}`), { method: "PATCH", body: JSON.stringify(payload) }),
  deletePickup: (tenantId: string, pickupId: string) => request<void>(tenantPath(tenantId, `pickup-deliveries/${encodeURIComponent(pickupId)}`), { method: "DELETE" }),
};
