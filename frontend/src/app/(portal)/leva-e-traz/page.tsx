"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Appointment, type Customer, type Pet, type PickupDelivery, type TenantMember } from "@/lib/api";
import { formatDateLong, formatTime, localDateInputValue } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

type Stop = { key: string; kind: "BUSCA" | "ENTREGA"; at: string; pickup: PickupDelivery; done: boolean };

const BUSCA_DONE = new Set(["PICKED_UP", "AT_SHOP", "EN_ROUTE_DELIVERY", "DELIVERED"]);
const statusLabels: Record<string, string> = {
  SCHEDULED: "Agendado", EN_ROUTE_PICKUP: "A caminho da busca", PICKED_UP: "Pet coletado", AT_SHOP: "No estabelecimento",
  EN_ROUTE_DELIVERY: "A caminho da entrega", DELIVERED: "Entregue", CANCELED: "Cancelado",
};
const nextStatus: Record<string, { value: string; label: string }> = {
  SCHEDULED: { value: "EN_ROUTE_PICKUP", label: "Iniciar busca" },
  EN_ROUTE_PICKUP: { value: "PICKED_UP", label: "Pet coletado" },
  PICKED_UP: { value: "AT_SHOP", label: "Chegou ao estabelecimento" },
  AT_SHOP: { value: "EN_ROUTE_DELIVERY", label: "Voltando" },
  EN_ROUTE_DELIVERY: { value: "DELIVERED", label: "Corrida concluída (ida e volta)" },
};
const field = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none transition focus:border-blue-700 disabled:opacity-60";

export default function PickupAgendaPage() {
  const { tenant } = usePortal();
  const [date, setDate] = useState(() => localDateInputValue(new Date()));
  const [rows, setRows] = useState<PickupDelivery[]>([]);
  const [appointments, setAppointments] = useState<Record<string, Appointment>>({});
  const [customers, setCustomers] = useState<Record<string, Customer>>({});
  const [pets, setPets] = useState<Record<string, Pet>>({});
  const [drivers, setDrivers] = useState<TenantMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [driverView, setDriverView] = useState("ALL");
  const available = Boolean(tenant && tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pickup_delivery === true);
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;

  // Use the establishment's local day once the tenant is known.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { if (tenant) setDate(localDateInputValue(new Date(), tenant.timezone)); }, [tenant]);

  const load = useCallback(async () => {
    if (!tenant || !available || !date) return;
    try {
      setRows(await api.pickups(tenant.tenant_id));
      // Names are a convenience: roles without access (e.g. drivers) still see addresses and times.
      const [appointmentRows, customerRows, petRows, memberRows] = await Promise.allSettled([
        api.appointments(tenant.tenant_id, date), api.customers(tenant.tenant_id), api.pets(tenant.tenant_id),
        canManage ? api.members(tenant.tenant_id) : Promise.resolve([] as TenantMember[]),
      ]);
      if (appointmentRows.status === "fulfilled") setAppointments(Object.fromEntries(appointmentRows.value.map((item) => [item.id, item])));
      if (customerRows.status === "fulfilled") setCustomers(Object.fromEntries(customerRows.value.map((item) => [item.id, item])));
      if (petRows.status === "fulfilled") setPets(Object.fromEntries(petRows.value.map((item) => [item.id, item])));
      if (memberRows.status === "fulfilled") setDrivers(memberRows.value.filter((member) => member.role === "DRIVER" && member.is_active));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar o leva e traz.");
    } finally {
      setLoading(false);
    }
  }, [tenant, available, date, canManage]);

  // Fetching is an external sync; state changes after the requests settle.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  const stops = useMemo<Stop[]>(() => {
    const zone = tenant?.timezone;
    const result: Stop[] = [];
    for (const pickup of rows) {
      if (pickup.status === "CANCELED") continue;
      const candidates: Stop[] = [
        { key: `${pickup.id}:busca`, kind: "BUSCA", at: pickup.planned_pickup_at, pickup, done: BUSCA_DONE.has(pickup.status) },
        { key: `${pickup.id}:entrega`, kind: "ENTREGA", at: pickup.planned_delivery_at, pickup, done: pickup.status === "DELIVERED" },
      ];
      for (const stop of candidates) if (localDateInputValue(new Date(stop.at), zone) === date) result.push(stop);
    }
    return result.sort((left, right) => left.at.localeCompare(right.at));
  }, [rows, date, tenant?.timezone]);

  async function advance(pickup: PickupDelivery, status: string) {
    if (!tenant) return;
    setBusy(pickup.id);
    try {
      const updated = await api.updatePickup(tenant.tenant_id, pickup.id, { status });
      setRows((current) => current.map((item) => item.id === pickup.id ? { ...item, ...updated } : item));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível atualizar a parada.");
    } finally { setBusy(""); }
  }

  async function assign(pickup: PickupDelivery, driverId: string) {
    if (!tenant || !canManage) return;
    setBusy(pickup.id);
    try {
      const updated = await api.updatePickup(tenant.tenant_id, pickup.id, { driver_user_id: driverId || null });
      setRows((current) => current.map((item) => item.id === pickup.id ? { ...item, ...updated } : item));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível atribuir o motorista.");
    } finally { setBusy(""); }
  }

  if (!tenant || !available) return <><PageTitle eyebrow="Logística essencial" title="Leva e traz" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">Leva e traz não está habilitado para este estabelecimento.</p></Panel></>;

  const visibleStops = stops.filter((stop) => driverView === "ALL" || (driverView === "NONE" ? !stop.pickup.driver_user_id : stop.pickup.driver_user_id === driverView));
  const buscas = visibleStops.filter((stop) => stop.kind === "BUSCA").length;
  const entregas = visibleStops.length - buscas;
  const subtitle = (() => { const parsed = new Date(`${date}T12:00:00Z`); return Number.isNaN(parsed.getTime()) ? date : formatDateLong(parsed, "UTC"); })();

  return <>
    <PageTitle eyebrow="Logística essencial" title="Leva e traz" description="Agenda própria das buscas e entregas, separada da agenda de banhos. Cada motorista faz uma parada por vez." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title={subtitle} subtitle={`${buscas} busca(s) · ${entregas} entrega(s)${canManage ? ` · ${drivers.length} motorista(s) ativo(s)` : ""}`}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        {canManage && <label className="text-[10px] font-bold uppercase tracking-[.12em] text-slate-500">Agenda de
          <select aria-label="Agenda do motorista" value={driverView} onChange={(event) => setDriverView(event.target.value)} className={`${field} ml-2`}>
            <option value="ALL">Todos os motoristas</option>
            {drivers.map((driver) => <option key={driver.user_id} value={driver.user_id}>{driver.email ?? driver.user_id.slice(0, 8)}</option>)}
            <option value="NONE">Sem motorista</option>
          </select>
        </label>}
        <label className="text-[10px] font-bold uppercase tracking-[.12em] text-slate-500">Dia
          <input type="date" value={date} onChange={(event) => { if (event.target.value) setDate(event.target.value); }} className={`${field} ml-2`} />
        </label>
        {canManage && drivers.length === 0 && <p className="rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-900">Nenhum motorista cadastrado: o sistema considera um motorista. Cadastre motoristas em Equipe para liberar mais horários simultâneos.</p>}
      </div>
      {loading ? <LoadingRows /> : visibleStops.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">Nenhuma busca ou entrega neste dia{driverView !== "ALL" ? " para esta agenda" : ""}.</p> : (
        <ul>
          {visibleStops.map((stop) => {
            const appointment = appointments[stop.pickup.appointment_id];
            const customer = appointment ? customers[appointment.customer_id] : undefined;
            const pet = appointment?.pet_id ? pets[appointment.pet_id] : undefined;
            const next = nextStatus[stop.pickup.status];
            const isMine = canManage || (tenant.role === "DRIVER");
            return <li key={stop.key} className={`flex flex-col gap-3 border-b border-slate-100 py-3 last:border-b-0 lg:flex-row lg:items-center ${stop.done ? "opacity-60" : ""}`}>
              <div className="w-20 shrink-0 text-sm font-bold text-slate-900">{formatTime(stop.at, tenant.timezone)}</div>
              <span className={`w-fit shrink-0 rounded-full px-2.5 py-1 text-[10px] font-semibold ${stop.kind === "BUSCA" ? "bg-blue-50 text-blue-800" : "bg-amber-50 text-amber-900"}`}>{stop.kind === "BUSCA" ? "Busca" : "Entrega"}</span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-slate-900">{pet?.name ?? "Pet"}{customer ? ` · ${customer.full_name}` : ""}</p>
                <p className="truncate text-xs text-slate-500">{stop.pickup.address_line}</p>
              </div>
              <span className="text-xs text-slate-600">{statusLabels[stop.pickup.status] ?? stop.pickup.status}</span>
              {canManage && <select aria-label="Motorista" disabled={busy === stop.pickup.id} className={field} value={stop.pickup.driver_user_id ?? ""} onChange={(event) => void assign(stop.pickup, event.target.value)}>
                <option value="">Sem motorista</option>
                {drivers.map((driver) => <option key={driver.user_id} value={driver.user_id}>{driver.email ?? driver.user_id.slice(0, 8)}</option>)}
              </select>}
              {isMine && next && !stop.done && <button type="button" disabled={busy === stop.pickup.id} onClick={() => void advance(stop.pickup, next.value)} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">{next.label}</button>}
            </li>;
          })}
        </ul>
      )}
    </Panel>
  </>;
}
