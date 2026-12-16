"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, type Appointment, type Conversation, type Customer, type PickupDelivery, type ReengagementItem, type Service } from "@/lib/api";
import { formatDateLong, formatTime, localDateInputValue } from "@/lib/format";
import { Avatar } from "@/components/avatar";
import { PageTitle, Panel, StatusPill } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

export default function DashboardPage() {
  const { tenant } = usePortal();
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [pickups, setPickups] = useState<PickupDelivery[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!tenant) return;
    const tasks: Promise<unknown>[] = [];
    const canReadAppointments = ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"].includes(tenant.role);
    if (canReadAppointments) tasks.push(api.appointments(tenant.tenant_id, localDateInputValue(new Date(), tenant.timezone)));
    const canReadConversations = ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role);
    const canReadPickups = tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pickup_delivery === true && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "DRIVER"].includes(tenant.role);
    if (canReadAppointments) {
      tasks.push(api.customers(tenant.tenant_id));
      tasks.push(api.services(tenant.tenant_id));
    }
    if (canReadConversations) tasks.push(api.conversations(tenant.tenant_id));
    if (canReadPickups) tasks.push(api.pickups(tenant.tenant_id));
    const results = await Promise.allSettled(tasks);
    setError("");
    let index = 0;
    if (canReadAppointments) {
      const appointmentsResult = results[index++];
      if (appointmentsResult?.status === "fulfilled") setAppointments(appointmentsResult.value as Appointment[]);
      else if (appointmentsResult?.status === "rejected") setError(appointmentsResult.reason instanceof Error ? appointmentsResult.reason.message : "Falha ao carregar a agenda.");
      const customerResult = results[index++];
      if (customerResult?.status === "fulfilled") setCustomers(customerResult.value as Customer[]);
      const servicesResult = results[index++];
      if (servicesResult?.status === "fulfilled") setServices(servicesResult.value as Service[]);
    } else {
      setAppointments([]);
    }
    if (canReadConversations) {
      const result = results[index++];
      if (result?.status === "fulfilled") setConversations(result.value as Conversation[]);
    }
    if (canReadPickups) {
      const result = results[index];
      if (result?.status === "fulfilled") setPickups(result.value as PickupDelivery[]);
    }
    setLoading(false);
  }, [tenant]);

  // Fetching is an external sync; load updates state only after the API promise settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);
  const today = tenant ? localDateInputValue(new Date(), tenant.timezone) : "";
  const completedToday = appointments.filter((appointment) => appointment.status === "COMPLETED").length;
  const ridesToday = pickups.filter((pickup) => pickup.status === "DELIVERED" && localDateInputValue(pickup.planned_delivery_at, tenant?.timezone) === today).length;
  const barber = tenant?.vertical_type === "BARBEARIA";
  const handoffCount = conversations.filter((conversation) => conversation.mode === "HUMAN_HANDOFF").length;

  return <>
    <PageTitle eyebrow="Seu dia, em um só lugar" title={`Bom dia${tenant ? `, equipe ${tenant.tenant_name}` : ""}`} description={`${formatDateLong(new Date(), tenant?.timezone)}. Aqui está o resumo da operação de hoje.`} action={<button onClick={() => void load()} className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Atualizar dados</button>} />
    {error && <div role="alert" className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{error}</div>}
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Metric title="Agendamentos de hoje" value={loading ? "—" : String(appointments.length)} hint="na agenda do estabelecimento" icon="▦" color="emerald" href="/agenda" />
      {tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"].includes(tenant.role) && <Metric title={barber ? "Atendidos hoje" : "Concluídos hoje"} value={loading ? "—" : String(completedToday)} hint={barber ? "clientes atendidos" : "atendimentos finalizados"} icon="✔" color="emerald" href="/agenda" />}
      {tenant?.vertical_type === "PETSHOP" && tenant.enabled_modules.pickup_delivery === true && <Metric title="Corridas concluídas hoje" value={loading ? "—" : String(ridesToday)} hint="ida e volta entregues" icon="⚑" color="blue" href="/leva-e-traz" />}
      {tenant?.vertical_type === "PETSHOP" && tenant.enabled_modules.pickup_delivery === true && <Metric title="Leva e traz" value={loading ? "—" : String(pickups.filter((pickup) => !["DELIVERED", "CANCELED"].includes(pickup.status)).length)} hint="entregas em andamento" icon="↗" color="blue" href="/leva-e-traz" />}
      {!barber && tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) && <Metric title="Conversas WhatsApp" value={loading ? "—" : String(conversations.length)} hint="atendidas por IA e equipe" icon="◉" color="violet" href="/whatsapp" />}
      {!barber && tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) && <Metric title="Precisam de você" value={loading ? "—" : String(handoffCount)} hint="aguardando atendimento da equipe" icon="✦" color={handoffCount ? "amber" : "slate"} href="/whatsapp" />}
    </div>
    <div className="mt-6 grid gap-5 xl:grid-cols-[1.5fr_1fr]">
      {tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"].includes(tenant.role) && <Panel title="Agenda do dia" subtitle={formatDateLong(new Date(), tenant?.timezone)} action={<Link href="/agenda" className="text-xs font-semibold text-blue-800 hover:text-blue-950">Ver agenda →</Link>}>
        {loading ? <div className="h-40 animate-pulse rounded-xl bg-slate-50" /> : appointments.length === 0 ? <div className="rounded-xl bg-slate-50 px-4 py-10 text-center"><span className="text-2xl">☀</span><p className="mt-2 text-sm font-medium text-slate-700">Agenda livre por enquanto</p><p className="mt-1 text-xs text-slate-500">Os novos agendamentos aparecem aqui.</p></div> : <div className="divide-y divide-slate-100">{appointments.slice(0, 6).map((appointment) => <div key={appointment.id} className="flex items-center gap-4 py-3.5"><span className="w-12 shrink-0 text-xs font-bold text-slate-700">{formatTime(appointment.starts_at, tenant?.timezone)}</span><span className="grid size-9 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-800">✳</span><div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold text-slate-800">{customers.find((customer) => customer.id === appointment.customer_id)?.full_name ?? "Cliente"}</p><p className="mt-0.5 truncate text-xs text-slate-500">{services.find((service) => service.id === appointment.service_id)?.name ?? "Atendimento"} · {appointment.pet_id ? "Pet" : ""} · {formatTime(appointment.starts_at, tenant?.timezone)} – {formatTime(appointment.ends_at, tenant?.timezone)}</p></div><StatusPill value={appointment.status} /></div>)}</div>}
      </Panel>}
      <Panel title="Atendimento WhatsApp" subtitle="Conversas recentes e solicitações que aguardam a equipe" action={<Link href="/whatsapp" className="text-xs font-semibold text-blue-800 hover:text-blue-950">Abrir inbox →</Link>}>
        {loading ? <div className="h-40 animate-pulse rounded-xl bg-slate-50" /> : conversations.length === 0 ? <div className="rounded-xl bg-slate-50 px-4 py-10 text-center"><span className="text-2xl">◉</span><p className="mt-2 text-sm font-medium text-slate-700">Nenhuma conversa recente</p><p className="mt-1 text-xs text-slate-500">As mensagens recebidas aparecem nesta área.</p></div> : <div className="space-y-3">{conversations.slice(0, 5).map((conversation) => <Link key={conversation.id} href="/whatsapp" className="flex items-center gap-3 rounded-xl border border-slate-100 p-3 hover:border-blue-200"><Avatar name={conversation.customer_name || conversation.remote_phone_e164} photoUrl={conversation.customer_photo_url} className="size-9 bg-slate-100 text-xs text-slate-600" /><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-800">{conversation.customer_name || conversation.remote_phone_e164}</span>{conversation.customer_name && <span className="block truncate text-[11px] text-slate-400">{conversation.remote_phone_e164}</span>}<span className="block text-[11px] text-slate-500">{new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: tenant?.timezone }).format(new Date(conversation.updated_at))}</span></span><StatusPill value={conversation.mode} /></Link>)}</div>}
      </Panel>
    </div>
    {tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) && <ReengagementPanel tenantId={tenant.tenant_id} petShop={!barber} timeZone={tenant.timezone} />}
  </>;
}

function ReengagementPanel({ tenantId, petShop, timeZone }: { tenantId: string; petShop: boolean; timeZone: string }) {
  const [items, setItems] = useState<ReengagementItem[] | null>(null);
  const [error, setError] = useState("");
  const [openKey, setOpenKey] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.reengagement(tenantId).then(setItems).catch((cause: unknown) => { setItems([]); setError(cause instanceof Error ? cause.message : "Não foi possível carregar as sugestões."); }); }, [tenantId]);
  const keyOf = (item: ReengagementItem) => `${item.customer_id}:${item.pet_id ?? ""}`;
  async function send(item: ReengagementItem) {
    setBusy(true);
    setError("");
    try {
      await api.sendReengagement(tenantId, item.customer_id, text);
      setItems((current) => (current ?? []).filter((entry) => entry.customer_id !== item.customer_id));
      setOpenKey("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível enviar a mensagem.");
    } finally {
      setBusy(false);
    }
  }
  return <div className="mt-6"><Panel title={petShop ? "Pets há muito tempo sem banho (+30 dias)" : "Clientes sem corte ou barba (+30 dias)"} subtitle="Revise a mensagem sugerida e clique em enviar, ou edite o texto antes.">
    {error && <div role="alert" className="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{error}</div>}
    {items === null ? <div className="h-24 animate-pulse rounded-xl bg-slate-50" /> : items.length === 0 ? <div className="rounded-xl bg-slate-50 px-4 py-8 text-center text-sm text-slate-600">Ninguém passou de 30 dias sem atendimento. 🎉</div> : <div className="divide-y divide-slate-100">{items.slice(0, 20).map((item) => <div key={keyOf(item)} className="py-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold text-slate-800">{petShop && item.pet_name ? `${item.pet_name} · ` : ""}{item.customer_name}</p><p className="text-xs text-slate-500">Último atendimento: {formatDateLong(item.last_service_at, timeZone)} ({item.days_since} dias)</p></div>
        <button type="button" onClick={() => { setOpenKey(openKey === keyOf(item) ? "" : keyOf(item)); setText(item.suggested_message); }} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">{openKey === keyOf(item) ? "Fechar" : "Enviar mensagem"}</button>
      </div>
      {openKey === keyOf(item) && <div className="mt-3 space-y-2"><textarea rows={3} maxLength={1000} value={text} onChange={(event) => setText(event.target.value)} className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-blue-700" /><div className="flex justify-end"><button type="button" disabled={busy || !text.trim()} onClick={() => void send(item)} className="rounded-lg bg-blue-800 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">{busy ? "Enviando..." : "Enviar no WhatsApp"}</button></div></div>}
    </div>)}</div>}
  </Panel></div>;
}

function Metric({ title, value, hint, icon, color, href }: { title: string; value: string; hint: string; icon: string; color: string; href: string }) {
  const tones: Record<string, string> = { emerald: "bg-blue-50 text-blue-800", blue: "bg-sky-50 text-sky-800", violet: "bg-violet-50 text-violet-800", amber: "bg-amber-50 text-amber-800", slate: "bg-slate-100 text-slate-700" };
  return <Link href={href} className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-[0_2px_8px_rgba(15,23,42,.025)] transition hover:-translate-y-0.5 hover:shadow-md"><div className="flex items-start justify-between"><span className="text-xs font-medium text-slate-500">{title}</span><span className={`grid size-9 place-items-center rounded-xl text-base ${tones[color]}`}>{icon}</span></div><p className="mt-4 text-3xl font-semibold tracking-tight">{value}</p><p className="mt-1 text-[11px] text-slate-500">{hint}</p></Link>;
}
