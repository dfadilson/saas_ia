"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { api, type Appointment, type Availability, type Customer, type Pet, type Professional, type Service } from "@/lib/api";
import { formatDateLong, formatTime, localDateInputValue } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, Panel, StatusPill } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

function formatAgendaSubtitle(dateValue: string): string {
  if (!dateValue) return "Carregando data...";
  const parsed = new Date(`${dateValue}T12:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return dateValue;
  return formatDateLong(parsed, "UTC");
}

export default function AgendaPage() {
  const { tenant } = usePortal();
  const [date, setDate] = useState(() => localDateInputValue(new Date()));
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [pets, setPets] = useState<Pet[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const [statusBusy, setStatusBusy] = useState("");
  const [professionals, setProfessionals] = useState<Professional[]>([]);
  const [agendaView, setAgendaView] = useState("ALL");
  const [confirmDelete, setConfirmDelete] = useState("");
  const [editing, setEditing] = useState<Appointment | null>(null);

  const load = useCallback(async () => {
    if (!tenant || !date) return;
    try {
      const [items, serviceItems, customerItems, petItems, professionalItems] = await Promise.all([
        api.appointments(tenant.tenant_id, date),
        api.services(tenant.tenant_id),
        api.customers(tenant.tenant_id),
        tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pets
          ? api.pets(tenant.tenant_id)
          : Promise.resolve([] as Pet[]),
        // Names of professionals are a convenience; the agenda still loads without them.
        api.professionals(tenant.tenant_id).catch(() => [] as Professional[]),
      ]);
      setProfessionals(professionalItems.filter((professional) => professional.is_active));
      setAppointments(items);
      setServices(serviceItems.filter((service) => service.is_active));
      setCustomers(customerItems);
      setPets(petItems);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar a agenda.");
    } finally {
      setLoading(false);
    }
  }, [tenant, date]);

  // Fetching is an external sync; load updates React state only after its API promise settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => {
    void load();
  }, [load]);

  // Initialize the date using the selected establishment's local day.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => {
    if (tenant) setDate(localDateInputValue(new Date(), tenant.timezone));
  }, [tenant?.tenant_id, tenant?.timezone]);

  const customerById = useMemo(
    () => new Map(customers.map((customer) => [customer.id, customer.full_name])),
    [customers]
  );
  const serviceById = useMemo(
    () => new Map(services.map((service) => [service.id, service.name])),
    [services]
  );
  const petById = useMemo(() => new Map(pets.map((pet) => [pet.id, pet.name])), [pets]);
  const showPets = tenant?.vertical_type === "PETSHOP" && tenant.enabled_modules.pets === true;
  const professionalById = useMemo(() => new Map(professionals.map((professional) => [professional.id, professional.display_name])), [professionals]);
  const canPickAgenda = tenant ? ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) && professionals.length > 0 : false;
  const visibleAppointments = appointments.filter((appointment) => !canPickAgenda || agendaView === "ALL" || appointment.professional_id === agendaView);

  const canDelete = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;

  async function removeAppointment(appointmentId: string) {
    if (!tenant || !canDelete) return;
    setStatusBusy(appointmentId);
    setError("");
    try {
      await api.deleteAppointment(tenant.tenant_id, appointmentId);
      setConfirmDelete("");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível excluir o agendamento.");
    } finally {
      setStatusBusy("");
    }
  }

  async function updateStatus(appointmentId: string, status: string) {
    if (!tenant) return;
    setStatusBusy(appointmentId);
    setError("");
    try {
      await api.updateAppointmentStatus(tenant.tenant_id, appointmentId, status);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível atualizar o atendimento.");
    } finally {
      setStatusBusy("");
    }
  }

  return (
    <>
      <PageTitle
        eyebrow="Organização da equipe"
        title="Agenda"
        description="Consulte os horários e acompanhe os atendimentos do estabelecimento."
        action={
          tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) ? (
            <button
              onClick={() => setOpen(true)}
              className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-900"
            >
              ＋ Novo agendamento
            </button>
          ) : undefined
        }
      />
      {error && (
        <div className="mb-5">
          <InlineError message={error} />
        </div>
      )}
      <Panel
        title="Atendimentos"
        subtitle={formatAgendaSubtitle(date)}
        action={
          <div className="flex flex-wrap items-center gap-2">
            {canPickAgenda && (
              <select
                aria-label="Agenda do profissional"
                value={agendaView}
                onChange={(event) => setAgendaView(event.target.value)}
                className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none focus:border-blue-700"
              >
                <option value="ALL">Agenda geral (todos)</option>
                {professionals.map((professional) => (
                  <option key={professional.id} value={professional.id}>{professional.display_name}</option>
                ))}
              </select>
            )}
            <input
              aria-label="Dia da agenda"
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
              className="rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-blue-700"
            />
          </div>
        }
      >
        {loading ? (
          <LoadingRows />
        ) : visibleAppointments.length === 0 ? (
          <EmptyAppointments onCreate={() => setOpen(true)} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left">
              <thead>
                <tr className="border-b border-slate-100 text-[10px] uppercase tracking-wider text-slate-400">
                  <th className="pb-3 font-semibold">Horário</th>
                  {professionals.length > 0 && <th className="pb-3 font-semibold">Atendente</th>}
                  <th className="pb-3 font-semibold">Cliente</th>
                  {showPets && <th className="pb-3 font-semibold">Pet</th>}
                  <th className="pb-3 font-semibold">Serviço</th>
                  <th className="pb-3 font-semibold">Status</th>
                  <th className="pb-3 font-semibold">Ações</th>
                  {canDelete && <th className="pb-3 text-right font-semibold">Excluir</th>}
                </tr>
              </thead>
              <tbody>
                {visibleAppointments.map((appointment) => {
                  const petShop = tenant?.vertical_type === "PETSHOP";
                  const closed = ["COMPLETED", "CANCELED", "NO_SHOW"].includes(appointment.status);
                  const startAction = appointment.status === "CONFIRMED" ? { value: "IN_PROGRESS", label: petShop ? "Iniciar banho" : "Iniciar atendimento" } : null;
                  const finishAction = appointment.status === "IN_PROGRESS" ? { value: "COMPLETED", label: petShop ? "Tratamento concluído" : "Atendimento concluído" } : null;
                  const canEdit = tenant ? ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) && !closed : false;
                  return (
                    <tr key={appointment.id} className="border-b border-slate-50 last:border-0">
                      <td className="py-4 text-sm font-semibold text-slate-800">
                        {formatTime(appointment.starts_at, tenant?.timezone)} –{" "}
                        {formatTime(appointment.ends_at, tenant?.timezone)}
                      </td>
                      {professionals.length > 0 && (
                        <td className="py-4 text-sm font-medium text-blue-800">
                          {appointment.professional_id ? professionalById.get(appointment.professional_id) ?? "—" : "—"}
                        </td>
                      )}
                      <td className="py-4 text-sm text-slate-700">
                        {customerById.get(appointment.customer_id) ?? "Cliente"}
                      </td>
                      {showPets && (
                        <td className="py-4 text-sm text-slate-600">
                          {appointment.pet_id ? petById.get(appointment.pet_id) ?? "Pet" : "—"}
                        </td>
                      )}
                      <td className="py-4 text-sm text-slate-600">
                        {serviceById.get(appointment.service_id) ?? "Serviço"}
                        {appointment.notes && <p className="mt-1 max-w-xs whitespace-pre-line rounded-lg bg-amber-50 px-2 py-1 text-[11px] text-amber-900">📝 {appointment.notes}</p>}
                      </td>
                      <td className="py-4">
                        <StatusPill value={appointment.status} />
                      </td>
                      <td className="py-4">
                        <div className="flex flex-wrap gap-2">
                          {startAction && <button type="button" disabled={statusBusy === appointment.id} onClick={() => void updateStatus(appointment.id, startAction.value)} className="rounded-lg bg-blue-800 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">{startAction.label}</button>}
                          {finishAction && <button type="button" disabled={statusBusy === appointment.id} onClick={() => void updateStatus(appointment.id, finishAction.value)} className="rounded-lg bg-blue-800 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">{finishAction.label}</button>}
                          {canEdit && <button type="button" onClick={() => setEditing(appointment)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Editar</button>}
                        </div>
                      </td>
                      {canDelete && (
                        <td className="py-4 text-right">
                          {confirmDelete === appointment.id ? (
                            <span className="inline-flex items-center gap-2 text-xs">
                              <span className="text-slate-600">Excluir?</span>
                              <button type="button" disabled={statusBusy === appointment.id} onClick={() => void removeAppointment(appointment.id)} className="rounded-lg bg-rose-600 px-2.5 py-1.5 font-semibold text-white disabled:opacity-50">Sim</button>
                              <button type="button" onClick={() => setConfirmDelete("")} className="rounded-lg border border-slate-200 px-2.5 py-1.5 font-semibold text-slate-600">Não</button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              aria-label={`Excluir agendamento de ${formatTime(appointment.starts_at, tenant?.timezone)}`}
                              title="Excluir agendamento"
                              onClick={() => setConfirmDelete(appointment.id)}
                              className="inline-grid size-9 place-items-center rounded-lg text-rose-600 transition hover:bg-rose-50"
                            >
                              <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" /></svg>
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {editing && tenant && (
        <EditAppointmentDialog
          tenantId={tenant.tenant_id}
          timeZone={tenant.timezone}
          appointment={editing}
          petName={editing.pet_id ? petById.get(editing.pet_id) : undefined}
          professionalNames={professionalById}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void load();
          }}
        />
      )}
      {open && tenant && ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) && (
        <AppointmentDialog
          tenantId={tenant.tenant_id}
          timeZone={tenant.timezone}
          vertical={tenant.vertical_type}
          modules={tenant.enabled_modules}
          role={tenant.role}
          services={services}
          customers={customers}
          pets={pets}
          professionalNames={professionalById}
          onClose={() => setOpen(false)}
          onCreated={() => {
            setOpen(false);
            void load();
          }}
        />
      )}
    </>
  );
}

function EditAppointmentDialog({ tenantId, timeZone, appointment, petName, professionalNames, onClose, onSaved }: { tenantId: string; timeZone: string; appointment: Appointment; petName?: string; professionalNames?: Map<string, string>; onClose: () => void; onSaved: () => void }) {
  const [day, setDay] = useState(() => localDateInputValue(appointment.starts_at, timeZone));
  const [slots, setSlots] = useState<Availability[]>([]);
  const [slotsKey, setSlotsKey] = useState("");
  const [slotIndex, setSlotIndex] = useState("");
  const [notes, setNotes] = useState(appointment.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const visibleSlots = slotsKey === day ? slots : [];
  const loadingSlots = slotsKey !== day;

  useEffect(() => {
    let active = true;
    api.availability(tenantId, day, appointment.service_id, appointment.pet_id ?? undefined, appointment.id)
      .then((data) => { if (active) { setSlots(data); setSlotsKey(day); setError(""); } })
      .catch((cause: unknown) => { if (active) { setSlots([]); setSlotsKey(day); setError(cause instanceof Error ? cause.message : "Falha ao consultar horários."); } });
    return () => { active = false; };
  }, [tenantId, day, appointment.service_id, appointment.pet_id, appointment.id]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const selected = slotIndex === "" ? null : visibleSlots[Number(slotIndex)];
    const notesChanged = notes.trim() !== (appointment.notes ?? "").trim();
    if (!selected && !notesChanged) { setError("Escolha um novo horário ou altere as observações."); return; }
    const payload: { starts_at?: string; professional_id?: string; notes?: string } = {};
    if (selected) {
      payload.starts_at = selected.starts_at;
      if (selected.professional_id) payload.professional_id = selected.professional_id;
    }
    if (notesChanged) payload.notes = notes;
    setBusy(true);
    try {
      await api.updateAppointment(tenantId, appointment.id, payload);
      onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível salvar as alterações.");
    } finally {
      setBusy(false);
    }
  }

  const inputClass = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 focus:ring-4 focus:ring-blue-700/10";
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section role="dialog" aria-modal="true" aria-labelledby="edit-appointment-title" className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl sm:p-8">
        <div className="mb-5 flex items-start justify-between">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-[.17em] text-blue-700">Agenda</p>
            <h2 id="edit-appointment-title" className="mt-1 text-xl font-semibold">Editar agendamento</h2>
            <p className="mt-1 text-xs text-slate-500">Atual: {formatDateLong(appointment.starts_at, timeZone)} às {formatTime(appointment.starts_at, timeZone)}{petName ? ` · ${petName}` : ""}</p>
          </div>
          <button aria-label="Fechar" onClick={onClose} className="grid size-9 place-items-center rounded-full bg-slate-100 text-lg">×</button>
        </div>
        <form onSubmit={submit} className="grid gap-4">
          <label className="text-xs font-semibold text-slate-700">Nova data
            <input type="date" min={localDateInputValue(new Date(), timeZone)} className={inputClass} value={day} onChange={(event) => { setDay(event.target.value); setSlotIndex(""); }} />
          </label>
          <label className="text-xs font-semibold text-slate-700">Novo horário (opcional)
            <select className={inputClass} value={slotIndex} onChange={(event) => setSlotIndex(event.target.value)}>
              <option value="">{loadingSlots ? "Consultando disponibilidade..." : visibleSlots.length ? "Manter o horário atual" : "Nenhum horário disponível nesta data"}</option>
              {visibleSlots.map((slot, index) => <option key={`${slot.starts_at}-${slot.professional_id ?? "capacity"}-${index}`} value={String(index)}>{formatTime(slot.starts_at, timeZone)}{slot.professional_id ? ` · ${professionalNames?.get(slot.professional_id) ?? "atendente"}` : ""}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-700">Observações para a equipe
            <textarea rows={3} maxLength={4000} className={inputClass} value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Ex.: pet bravo, precisa de focinheira" />
          </label>
          {error && <InlineError message={error} />}
          <div className="mt-1 flex justify-end gap-3 border-t border-slate-100 pt-5">
            <button type="button" onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-600">Cancelar</button>
            <button disabled={busy} className="rounded-xl bg-blue-800 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar alterações"}</button>
          </div>
        </form>
      </section>
    </div>
  );
}

function EmptyAppointments({ onCreate }: { onCreate: () => void }) {
  return (
    <div className="rounded-xl bg-slate-50 px-4 py-12 text-center">
      <span className="text-3xl text-blue-700">▦</span>
      <p className="mt-3 text-sm font-semibold text-slate-800">Nenhum horário cadastrado neste dia</p>
      <p className="mt-1 text-xs text-slate-500">A disponibilidade é consultada no backend antes de salvar.</p>
      <button onClick={onCreate} className="mt-4 text-xs font-semibold text-blue-800">
        Criar agendamento →
      </button>
    </div>
  );
}

function AppointmentDialog({
  tenantId,
  timeZone,
  vertical,
  modules,
  role,
  services,
  customers,
  pets,
  professionalNames,
  onClose,
  onCreated,
}: {
  tenantId: string;
  timeZone: string;
  vertical: string;
  modules: Record<string, boolean>;
  role: string;
  services: Service[];
  customers: Customer[];
  pets: Pet[];
  professionalNames?: Map<string, string>;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [serviceId, setServiceId] = useState(services[0]?.id ?? "");
  const [customerId, setCustomerId] = useState("");
  const [petId, setPetId] = useState("");
  const [day, setDay] = useState(() => localDateInputValue(new Date(), timeZone));
  const [slots, setSlots] = useState<Availability[]>([]);
  const [slotsKey, setSlotsKey] = useState("");
  const [slotIndex, setSlotIndex] = useState("");
  const [requiresPickup, setRequiresPickup] = useState(false);
  const [pickupAddress, setPickupAddress] = useState("");
  const [pickupLeg, setPickupLeg] = useState<"BOTH" | "PICKUP_ONLY" | "DELIVERY_ONLY">("BOTH");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Initialize the date according to the selected tenant's timezone.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => {
    setDay(localDateInputValue(new Date(), timeZone));
  }, [timeZone]);

  const ownedPets = pets.filter((pet) => pet.customer_id === customerId);
  const requiresPet = vertical === "PETSHOP" && modules.pets === true;
  const canCreatePickup =
    vertical === "PETSHOP" && modules.pickup_delivery === true && ["TENANT_ADMIN", "MANAGER"].includes(role);
  const availabilityKey = `${serviceId}:${day}:${petId}`;
  const visibleSlots = slotsKey === availabilityKey ? slots : [];
  const loadingSlots = Boolean(serviceId && day && slotsKey !== availabilityKey);

  useEffect(() => {
    if (!serviceId || !day || (requiresPet && !petId)) return;
    let active = true;
    api
      .availability(tenantId, day, serviceId, petId || undefined)
      .then((data) => {
        if (active) {
          setSlots(data);
          setSlotsKey(availabilityKey);
          setError("");
        }
      })
      .catch((cause: unknown) => {
        if (active) {
          setSlots([]);
          setSlotsKey(availabilityKey);
          setError(cause instanceof Error ? cause.message : "Falha ao consultar horários.");
        }
      });
    return () => {
      active = false;
    };
  }, [tenantId, serviceId, day, petId, requiresPet, availabilityKey]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const selected = visibleSlots[Number(slotIndex)];
    if (!customerId || !serviceId || slotIndex === "" || !selected || (requiresPet && !petId)) {
      setError(requiresPet ? "Preencha cliente, pet, serviço e horário." : "Preencha cliente, serviço e horário.");
      return;
    }
    setBusy(true);
    try {
      await api.createAppointment(tenantId, {
        customer_id: customerId,
        pet_id: petId || null,
        service_id: serviceId,
        professional_id: selected.professional_id,
        starts_at: selected.starts_at,
        ends_at: selected.ends_at,
        requires_pickup: requiresPickup,
        pickup: requiresPickup ? { address_line: pickupAddress, leg: pickupLeg } : null,
      });
      onCreated();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível salvar o agendamento.");
    } finally {
      setBusy(false);
    }
  }

  const inputClass =
    "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 focus:ring-4 focus:ring-blue-700/10";

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="appointment-title"
        className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl sm:p-8"
      >
        <div className="mb-6 flex items-start justify-between">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-[.17em] text-blue-700">Agenda</p>
            <h2 id="appointment-title" className="mt-1 text-xl font-semibold">
              Novo agendamento
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Os horários abaixo vêm da disponibilidade validada pelo backend.
            </p>
          </div>
          <button
            aria-label="Fechar"
            onClick={onClose}
            className="grid size-9 place-items-center rounded-full bg-slate-100 text-lg"
          >
            ×
          </button>
        </div>
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <label className="text-xs font-semibold text-slate-700">
            Cliente
            <select
              required
              className={inputClass}
              value={customerId}
              onChange={(event) => {
                setCustomerId(event.target.value);
                setPetId("");
              }}
            >
              <option value="">Selecione um cliente</option>
              {customers.map((customer) => (
                <option key={customer.id} value={customer.id}>
                  {customer.full_name}
                </option>
              ))}
            </select>
          </label>
          {requiresPet && (
            <label className="text-xs font-semibold text-slate-700">
              Pet
              <select
                required
                className={inputClass}
                value={petId}
                onChange={(event) => setPetId(event.target.value)}
              >
                <option value="">Selecione um pet</option>
                {ownedPets.map((pet) => (
                  <option key={pet.id} value={pet.id}>
                    {pet.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="text-xs font-semibold text-slate-700">
            Serviço
            <select
              required
              className={inputClass}
              value={serviceId}
              onChange={(event) => {
                setServiceId(event.target.value);
                setSlotIndex("");
              }}
            >
              <option value="">Selecione um serviço</option>
              {services.map((service) => (
                <option key={service.id} value={service.id}>
                  {service.name} · {service.duration_minutes} min
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-700">
            Data
            <input
              required
              type="date"
              min={localDateInputValue(new Date(), timeZone)}
              className={inputClass}
              value={day}
              onChange={(event) => {
                setDay(event.target.value);
                setSlotIndex("");
              }}
            />
          </label>
          <label className="text-xs font-semibold text-slate-700 sm:col-span-2">
            Horário disponível
            <select
              required
              className={inputClass}
              value={slotIndex}
              onChange={(event) => setSlotIndex(event.target.value)}
            >
              <option value="">
                {loadingSlots
                  ? "Consultando disponibilidade..."
                  : visibleSlots.length
                    ? "Selecione um horário"
                    : "Nenhum horário disponível nesta data"}
              </option>
              {visibleSlots.map((slot, index) => (
                <option
                  key={`${slot.starts_at}-${slot.professional_id ?? "capacity"}-${index}`}
                  value={String(index)}
                >
                  {formatTime(slot.starts_at, timeZone)}
                  {slot.professional_id ? ` · ${professionalNames?.get(slot.professional_id) ?? "profissional"}` : " · capacidade geral"}
                </option>
              ))}
            </select>
          </label>
          {canCreatePickup && (
            <div className="sm:col-span-2">
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={requiresPickup}
                  onChange={(event) => setRequiresPickup(event.target.checked)}
                  className="size-4 accent-blue-700"
                />
                Incluir leva e traz
              </label>
              {requiresPickup && (
                <label className="mt-3 block text-xs font-semibold text-slate-700">
                  Tipo de leva e traz
                  <select className={inputClass} value={pickupLeg} onChange={(event) => setPickupLeg(event.target.value as "BOTH" | "PICKUP_ONLY" | "DELIVERY_ONLY")}>
                    <option value="BOTH">Busca e entrega</option>
                    <option value="PICKUP_ONLY">Só busca (o cliente retira o pet)</option>
                    <option value="DELIVERY_ONLY">Só entrega (o cliente traz o pet)</option>
                  </select>
                </label>
              )}
              {requiresPickup && (
                <label className="mt-3 block text-xs font-semibold text-slate-700">
                  Endereço para coleta ou entrega
                  <input
                    required
                    minLength={5}
                    maxLength={500}
                    className={inputClass}
                    value={pickupAddress}
                    onChange={(event) => setPickupAddress(event.target.value)}
                    placeholder="Rua, número, bairro e cidade"
                  />
                </label>
              )}
            </div>
          )}
          {error && (
            <div className="sm:col-span-2">
              <InlineError message={error} />
            </div>
          )}
          <div className="mt-2 flex justify-end gap-3 border-t border-slate-100 pt-5 sm:col-span-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-600"
            >
              Cancelar
            </button>
            <button
              disabled={busy || loadingSlots || !visibleSlots.length}
              className="rounded-xl bg-blue-800 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50"
            >
              {busy ? "Salvando..." : "Criar agendamento"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
