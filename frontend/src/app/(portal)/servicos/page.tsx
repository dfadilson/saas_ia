"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Service } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const field = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none transition focus:border-blue-700 disabled:opacity-60";
const rowGrid = "grid gap-3 lg:grid-cols-[minmax(160px,1.2fr)_120px_110px_minmax(180px,1.6fr)_110px_100px] lg:items-center";

function parsePriceCents(raw: string): number | null {
  const parsed = Number(raw.trim().replace(",", "."));
  if (!raw.trim() || !Number.isFinite(parsed) || parsed < 0 || parsed > 21_000_000) return null;
  return Math.round(parsed * 100);
}

function parseMinutes(raw: string): number | null {
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed >= 1 && parsed <= 1440 ? parsed : null;
}

function ServiceRow({ service, canManage, onChanged }: { service: Service; canManage: boolean; onChanged: (service: Service) => void }) {
  const { tenant } = usePortal();
  const [name, setName] = useState(service.name);
  const [price, setPrice] = useState((service.price_cents / 100).toFixed(2));
  const [minutes, setMinutes] = useState(String(service.duration_minutes));
  const [notes, setNotes] = useState(service.description ?? "");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; message: string } | null>(null);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const cents = parsePriceCents(price);
    const duration = parseMinutes(minutes);
    if (!name.trim() || cents === null || duration === null) {
      setFeedback({ kind: "error", message: "Informe nome, preço e duração válidos." });
      return;
    }
    if (service.is_active && cents <= 0) {
      setFeedback({ kind: "error", message: "Serviço ativo precisa de preço maior que zero." });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const saved = await api.updateService(tenant.tenant_id, service.id, { name: name.trim(), price_cents: cents, duration_minutes: duration, description: notes.trim() || null });
      onChanged({ ...service, ...saved });
      setFeedback({ kind: "saved", message: "Salvo." });
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  async function toggle() {
    if (!tenant || !canManage) return;
    const cents = parsePriceCents(price);
    if (!service.is_active && (cents === null || cents <= 0)) {
      setFeedback({ kind: "error", message: "Defina e salve um preço maior que zero antes de ativar." });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const saved = await api.setServiceStatus(tenant.tenant_id, service.id, !service.is_active);
      onChanged({ ...service, ...saved });
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível alterar o serviço." });
    } finally {
      setBusy(false);
    }
  }

  const disabled = !canManage || busy;
  return (
    <li className={`border-b border-slate-100 py-3 last:border-b-0 ${service.is_active ? "" : "opacity-70"}`}>
      <form onSubmit={save} className={rowGrid}>
        <input aria-label="Nome do serviço" required maxLength={160} disabled={disabled} className={`${field} w-full font-semibold`} value={name} onChange={(event) => { setName(event.target.value); setFeedback(null); }} />
        <input aria-label={`Preço de ${service.name}`} type="number" min="0" step="0.01" inputMode="decimal" disabled={disabled} className={`${field} w-full`} value={price} onChange={(event) => { setPrice(event.target.value); setFeedback(null); }} placeholder="0,00" />
        <input aria-label={`Duração de ${service.name}`} type="number" min="1" max="1440" disabled={disabled} className={`${field} w-full`} value={minutes} onChange={(event) => { setMinutes(event.target.value); setFeedback(null); }} placeholder="min" />
        <input aria-label={`Observação de ${service.name}`} maxLength={4000} disabled={disabled} className={`${field} w-full`} value={notes} onChange={(event) => { setNotes(event.target.value); setFeedback(null); }} placeholder="Observação (a IA pode usar)" />
        {canManage ? <button type="button" onClick={() => void toggle()} disabled={busy} className={`rounded-lg px-3 py-2 text-xs font-semibold ${service.is_active ? "bg-blue-50 text-blue-800" : "bg-slate-100 text-slate-500"} disabled:opacity-60`}>{service.is_active ? "Ativo" : "Inativo"}</button> : <span className="text-xs text-slate-500">{service.is_active ? "Ativo" : "Inativo"}</span>}
        <div className="flex flex-col items-start gap-1 lg:items-end">
          {canManage && <button type="submit" disabled={busy} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-900 disabled:opacity-60">{busy ? "Salvando..." : "Salvar"}</button>}
          <div aria-live="polite" role={feedback?.kind === "error" ? "alert" : "status"} className="min-h-4">
            {feedback && <span className={`text-[10px] font-semibold ${feedback.kind === "saved" ? "text-emerald-700" : "text-rose-700"}`}>{feedback.message}</span>}
          </div>
        </div>
      </form>
    </li>
  );
}

export default function ServicesPage() {
  const { tenant } = usePortal();
  const [services, setServices] = useState<Service[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [price, setPrice] = useState("");
  const [minutes, setMinutes] = useState("30");
  const [notes, setNotes] = useState("");
  const [creating, setCreating] = useState(false);
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;

  const load = useCallback(async () => {
    if (!tenant) return;
    try {
      setServices(await api.services(tenant.tenant_id));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar os serviços.");
    } finally {
      setLoading(false);
    }
  }, [tenant]);

  // Fetching is an external sync; load updates state only after API promises settle.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const cents = parsePriceCents(price);
    const duration = parseMinutes(minutes);
    if (!name.trim() || cents === null || cents <= 0 || duration === null) {
      setError("Informe nome, preço maior que zero e duração do novo serviço.");
      return;
    }
    setCreating(true);
    try {
      const created = await api.createService(tenant.tenant_id, { name: name.trim(), price_cents: cents, duration_minutes: duration, description: notes.trim() || null, is_active: true });
      setServices((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name, "pt-BR")));
      setName(""); setPrice(""); setNotes("");
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar o serviço.");
    } finally {
      setCreating(false);
    }
  }

  return <>
    <PageTitle eyebrow="Catálogo operacional" title="Serviços" description="Um serviço por linha, com preço, duração e observação. A IA usa esta lista para informar valores e agendar." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Catálogo de serviços" subtitle={`${services.filter((item) => item.is_active).length} serviço(s) ativo(s)`}>
      {canManage && <form onSubmit={create} className="mb-4 flex flex-wrap items-end gap-2 rounded-xl border border-slate-100 bg-slate-50 p-3">
        <input required aria-label="Nome do novo serviço" maxLength={160} className={`${field} min-w-48`} placeholder="Novo serviço (ex.: Corte masculino)" value={name} onChange={(event) => setName(event.target.value)} />
        <input required aria-label="Preço do novo serviço" type="number" min="0" step="0.01" className={`${field} w-28`} placeholder="Preço R$" value={price} onChange={(event) => setPrice(event.target.value)} />
        <input required aria-label="Duração do novo serviço" type="number" min="1" max="1440" className={`${field} w-24`} placeholder="Minutos" value={minutes} onChange={(event) => setMinutes(event.target.value)} />
        <input aria-label="Observação do novo serviço" maxLength={4000} className={`${field} min-w-48 flex-1`} placeholder="Observação (opcional)" value={notes} onChange={(event) => setNotes(event.target.value)} />
        <button disabled={creating} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">{creating ? "Adicionando..." : "＋ Serviço"}</button>
      </form>}
      {loading ? <LoadingRows /> : services.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">Nenhum serviço cadastrado.</p> : <>
        <div className={`hidden px-1 pb-2 text-[10px] font-bold uppercase tracking-[.12em] text-slate-400 lg:grid ${rowGrid}`}>
          <span>Serviço</span><span>Preço (R$)</span><span>Duração (min)</span><span>Observação</span><span>Status</span><span className="text-right">Salvar</span>
        </div>
        <ul>{services.map((service) => <ServiceRow key={service.id} service={service} canManage={canManage} onChanged={(next) => setServices((current) => current.map((item) => item.id === next.id ? next : item))} />)}</ul>
      </>}
    </Panel>
  </>;
}
