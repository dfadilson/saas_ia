"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Appointment, type Customer, type Pet, type PickupDelivery, type TenantMember } from "@/lib/api";
import { formatDateLong, formatTime, localDateInputValue } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

// `together` lists every pet of a shared trip (same trip_group_id), including the stop's own pickup; empty for a single pet.
type Stop = { key: string; kind: "BUSCA" | "ENTREGA"; at: string; pickup: PickupDelivery; done: boolean; together: PickupDelivery[] };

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
// One-way legs skip the half the shop does not run (same steps the backend allows for drivers).
const nextStatusPickupOnly: Record<string, { value: string; label: string }> = {
  ...nextStatus,
  AT_SHOP: { value: "DELIVERED", label: "Pet retirado pelo cliente" },
};
const nextStatusDeliveryOnly: Record<string, { value: string; label: string }> = {
  SCHEDULED: { value: "AT_SHOP", label: "Pet recebido no estabelecimento" },
  AT_SHOP: { value: "EN_ROUTE_DELIVERY", label: "Iniciar entrega" },
  EN_ROUTE_DELIVERY: { value: "DELIVERED", label: "Entrega concluída" },
};
const legLabels: Record<string, string> = { PICKUP_ONLY: "Só busca", DELIVERY_ONLY: "Só entrega" };
function nextStatusFor(pickup: PickupDelivery): { value: string; label: string } | undefined {
  const table = pickup.leg === "PICKUP_ONLY" ? nextStatusPickupOnly : pickup.leg === "DELIVERY_ONLY" ? nextStatusDeliveryOnly : nextStatus;
  return table[pickup.status];
}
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
  const [editingId, setEditingId] = useState("");
  const [editAddress, setEditAddress] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [confirmDelete, setConfirmDelete] = useState("");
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
      // Only the stops the shop actually runs: both for the round trip, one for a one-way leg.
      const candidates: Stop[] = [];
      if (pickup.leg !== "DELIVERY_ONLY") candidates.push({ key: `${pickup.id}:busca`, kind: "BUSCA", at: pickup.planned_pickup_at, pickup, done: BUSCA_DONE.has(pickup.status), together: [] });
      if (pickup.leg !== "PICKUP_ONLY") candidates.push({ key: `${pickup.id}:entrega`, kind: "ENTREGA", at: pickup.planned_delivery_at, pickup, done: pickup.status === "DELIVERED", together: [] });
      for (const stop of candidates) if (localDateInputValue(new Date(stop.at), zone) === date) result.push(stop);
    }
    // Pets of the same shared trip are one stop: one pickup and one delivery for all of them.
    const merged: Stop[] = [];
    const byTrip = new Map<string, Stop>();
    for (const stop of result) {
      const trip = stop.pickup.trip_group_id;
      if (!trip) { merged.push(stop); continue; }
      const mapKey = `${trip}:${stop.kind}`;
      const first = byTrip.get(mapKey);
      if (first) { first.together.push(stop.pickup); continue; }
      const head = { ...stop, key: mapKey, together: [stop.pickup] };
      byTrip.set(mapKey, head);
      merged.push(head);
    }
    return merged.sort((left, right) => left.at.localeCompare(right.at));
  }, [rows, date, tenant?.timezone]);

  async function advance(pickup: PickupDelivery, status: string) {
    if (!tenant) return;
    setBusy(pickup.id);
    try {
      const updated = await api.updatePickup(tenant.tenant_id, pickup.id, { status });
      // A shared trip moves every pet at once; reload so all of them show the new step.
      if (pickup.trip_group_id) setRows(await api.pickups(tenant.tenant_id));
      else setRows((current) => current.map((item) => item.id === pickup.id ? { ...item, ...updated } : item));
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
      if (pickup.trip_group_id) setRows(await api.pickups(tenant.tenant_id));
      else setRows((current) => current.map((item) => item.id === pickup.id ? { ...item, ...updated } : item));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível atribuir o motorista.");
    } finally { setBusy(""); }
  }

  async function saveEdit(pickup: PickupDelivery) {
    if (!tenant || !canManage) return;
    setBusy(pickup.id);
    try {
      const updated = await api.updatePickup(tenant.tenant_id, pickup.id, { address_line: editAddress.trim(), notes: editNotes.trim() });
      setRows((current) => current.map((item) => item.id === pickup.id ? { ...item, ...updated } : item));
      setEditingId("");
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível salvar o leva e traz.");
    } finally { setBusy(""); }
  }

  async function remove(pickup: PickupDelivery) {
    if (!tenant || !canManage) return;
    setBusy(pickup.id);
    try {
      await api.deletePickup(tenant.tenant_id, pickup.id);
      setRows((current) => current.filter((item) => item.id !== pickup.id));
      setConfirmDelete("");
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível excluir o leva e traz.");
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
            // Shared trip: name every pet of the trip (e.g. "Seiya e Mel").
            const tripNames = stop.together.length > 1 ? stop.together.map((member) => { const memberPet = appointments[member.appointment_id]?.pet_id; return (memberPet ? pets[memberPet]?.name : undefined) ?? "Pet"; }) : [];
            const next = nextStatusFor(stop.pickup);
            const isMine = canManage || (tenant.role === "DRIVER");
            return <li key={stop.key} className={`flex flex-col gap-3 border-b border-slate-100 py-3 last:border-b-0 lg:flex-row lg:flex-wrap lg:items-center ${stop.done ? "opacity-60" : ""}`}>
              <div className="w-20 shrink-0 text-sm font-bold text-slate-900">{formatTime(stop.at, tenant.timezone)}</div>
              <span className={`w-fit shrink-0 rounded-full px-2.5 py-1 text-[10px] font-semibold ${stop.kind === "BUSCA" ? "bg-blue-50 text-blue-800" : "bg-amber-50 text-amber-900"}`}>{stop.kind === "BUSCA" ? "Busca" : "Entrega"}</span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-slate-900">{tripNames.length > 1 ? tripNames.join(" e ") : (pet?.name ?? "Pet")}{customer ? ` · ${customer.full_name}` : ""}{stop.pickup.leg && legLabels[stop.pickup.leg] ? ` · ${legLabels[stop.pickup.leg]}` : ""}{tripNames.length > 1 ? " · viagem juntos" : ""}</p>
                <p className="truncate text-xs text-slate-500">{stop.pickup.address_line}</p>
                {stop.pickup.notes && <p className="truncate text-[11px] text-amber-900">📝 {stop.pickup.notes}</p>}
              </div>
              <span className="text-xs text-slate-600">{statusLabels[stop.pickup.status] ?? stop.pickup.status}</span>
              {canManage && <select aria-label="Motorista" disabled={busy === stop.pickup.id} className={field} value={stop.pickup.driver_user_id ?? ""} onChange={(event) => void assign(stop.pickup, event.target.value)}>
                <option value="">Sem motorista</option>
                {drivers.map((driver) => <option key={driver.user_id} value={driver.user_id}>{driver.email ?? driver.user_id.slice(0, 8)}</option>)}
              </select>}
              {isMine && next && !stop.done && <button type="button" disabled={busy === stop.pickup.id} onClick={() => void advance(stop.pickup, next.value)} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">{next.label}</button>}
              {canManage && (confirmDelete === stop.pickup.id ? <span className="inline-flex items-center gap-2 text-xs"><span className="text-slate-600">Excluir leva e traz?</span><button type="button" disabled={busy === stop.pickup.id} onClick={() => void remove(stop.pickup)} className="rounded-lg bg-rose-600 px-2.5 py-1.5 font-semibold text-white disabled:opacity-50">Sim</button><button type="button" onClick={() => setConfirmDelete("")} className="rounded-lg border border-slate-200 px-2.5 py-1.5 font-semibold text-slate-600">Não</button></span> : <span className="inline-flex items-center gap-1">
                <button type="button" onClick={() => { setEditingId(editingId === stop.pickup.id ? "" : stop.pickup.id); setEditAddress(stop.pickup.address_line); setEditNotes(stop.pickup.notes ?? ""); }} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Editar</button>
                <button type="button" aria-label="Excluir leva e traz" title="Excluir leva e traz" onClick={() => setConfirmDelete(stop.pickup.id)} className="inline-grid size-9 place-items-center rounded-lg text-rose-600 transition hover:bg-rose-50"><svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" /></svg></button>
              </span>)}
              {canManage && editingId === stop.pickup.id && <div className="grid w-full gap-2 rounded-xl bg-slate-50 p-3 lg:basis-full">
                <label className="text-[11px] font-semibold text-slate-700">Endereço<input minLength={5} maxLength={500} value={editAddress} onChange={(event) => setEditAddress(event.target.value)} className={`${field} mt-1 w-full`} /></label>
                <label className="text-[11px] font-semibold text-slate-700">Observações<textarea rows={2} maxLength={1000} value={editNotes} onChange={(event) => setEditNotes(event.target.value)} className={`${field} mt-1 w-full`} /></label>
                <p className="text-[11px] text-slate-500">Para mudar o horário, edite o agendamento na Agenda: a busca e a entrega acompanham.</p>
                <div className="flex justify-end gap-2"><button type="button" onClick={() => setEditingId("")} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600">Cancelar</button><button type="button" disabled={busy === stop.pickup.id || editAddress.trim().length < 5} onClick={() => void saveEdit(stop.pickup)} className="rounded-lg bg-blue-800 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Salvar</button></div>
              </div>}
            </li>;
          })}
        </ul>
      )}
    </Panel>
  </>;
}
