"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Service, type ServiceVariant } from "@/lib/api";
import { formatCurrency } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const sizes = ["SMALL", "MEDIUM", "LARGE", "GIANT"] as const;
const sizeLabels: Record<string, string> = { SMALL: "Pequeno", MEDIUM: "Médio", LARGE: "Grande", GIANT: "Gigante", ALL: "Todos os portes" };

export default function ServicesPage() {
  const { tenant } = usePortal();
  const [services, setServices] = useState<Service[]>([]);
  const [variants, setVariants] = useState<Record<string, ServiceVariant[]>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<Service | null>(null);
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const load = useCallback(async () => {
    if (!tenant) return;
    try {
      const rows = await api.services(tenant.tenant_id);
      setServices(rows);
      setVariants(Object.fromEntries(rows.map((item) => [item.id, item.variants ?? []])));
      setError("");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar os serviços."); }
    finally { setLoading(false); }
  }, [tenant]);
  // Fetching is an external sync; load updates state only after API promises settle.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function toggleService(service: Service) {
    if (!tenant || !canManage) return;
    try { await api.setServiceStatus(tenant.tenant_id, service.id, !service.is_active); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível alterar o serviço."); }
  }
  async function toggleVariant(serviceId: string, variant: ServiceVariant) {
    if (!tenant || !canManage) return;
    try { await api.setVariantStatus(tenant.tenant_id, serviceId, variant.id, !variant.is_active); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível alterar a variação."); }
  }

  return <>
    <PageTitle eyebrow="Catálogo operacional" title="Serviços" description="Configure valores por porte e pause serviços quando a operação precisar." action={canManage ? <button onClick={() => setOpen(true)} className="rounded-xl bg-emerald-800 px-4 py-2.5 text-sm font-semibold text-white">＋ Novo serviço</button> : undefined} />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Catálogo de serviços" subtitle={`${services.filter((item) => item.is_active).length} serviço(s) ativo(s)`}>
      {loading ? <LoadingRows /> : services.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">Nenhum serviço cadastrado.</p> : <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{services.map((service) => <article key={service.id} className="rounded-xl border border-slate-100 p-5">
        <div className="flex items-start justify-between gap-3"><span className="grid size-10 place-items-center rounded-xl bg-emerald-50 text-lg text-emerald-800">✳</span>{canManage ? <div className="flex items-center gap-3"><button type="button" onClick={() => setEditing(service)} className="text-[10px] font-semibold text-slate-600">Editar</button><button type="button" role="switch" aria-checked={service.is_active} onClick={() => void toggleService(service)} className={`rounded-full px-3 py-1.5 text-[10px] font-semibold ${service.is_active ? "bg-emerald-50 text-emerald-800" : "bg-slate-100 text-slate-500"}`}>{service.is_active ? "Ativo · pausar" : "Pausado · ativar"}</button></div> : <span className="rounded-full bg-slate-100 px-3 py-1.5 text-[10px]">{service.is_active ? "Ativo" : "Pausado"}</span>}</div>
        <h2 className="mt-4 font-semibold">{service.name}</h2><p className="mt-1 min-h-10 text-xs leading-5 text-slate-500">{service.description || "Sem descrição"}</p>
        <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3"><span className="text-xs text-slate-500">Base · {service.duration_minutes} min</span><span className="text-sm font-bold text-slate-800">{formatCurrency(service.price_cents)}</span></div>
        {!!variants[service.id]?.length && <div className="mt-3 space-y-2">{variants[service.id].map((variant) => <div key={variant.id} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs"><span>{sizeLabels[variant.pet_size]} · {variant.duration_minutes} min · {formatCurrency(Math.round(Number(variant.price) * 100))}</span>{canManage && <button type="button" role="switch" aria-checked={variant.is_active} onClick={() => void toggleVariant(service.id, variant)} className={`font-semibold ${variant.is_active ? "text-emerald-800" : "text-slate-400"}`}>{variant.is_active ? "Ativa" : "Pausada"}</button>}</div>)}</div>}
      </article>)}</div>}
    </Panel>
    {(open || editing) && tenant && <ServiceDialog tenantId={tenant.tenant_id} service={editing ?? undefined} variants={editing ? variants[editing.id] ?? [] : []} onClose={() => { setOpen(false); setEditing(null); }} onCreated={() => { setOpen(false); setEditing(null); void load(); }} />}
  </>;
}

function ServiceDialog({ tenantId, service, variants, onClose, onCreated }: { tenantId: string; service?: Service; variants: ServiceVariant[]; onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState(service?.name ?? ""); const [description, setDescription] = useState(service?.description ?? ""); const [minutes, setMinutes] = useState(String(service?.duration_minutes ?? 60)); const [price, setPrice] = useState(service ? (service.price_cents / 100).toFixed(2) : ""); const [mode, setMode] = useState<"ALL" | "SIZES">(variants.some((item) => item.pet_size === "ALL") ? "ALL" : "SIZES");
  const [rows, setRows] = useState<Record<string, { minutes: string; price: string }>>(() => Object.fromEntries(variants.filter((item) => item.pet_size !== "ALL").map((item) => [item.pet_size, { minutes: String(item.duration_minutes), price: String(item.price) }]))); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-3 text-sm outline-none focus:border-emerald-700";
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      if (mode === "SIZES" && sizes.some((size) => Boolean(rows[size]?.minutes) !== Boolean(rows[size]?.price))) throw new Error("Informe preço e duração juntos para cada porte configurado.");
      const base = { name: name.trim(), description: description.trim() || null, duration_minutes: Number(minutes), price_cents: Math.round(Number(price.replace(",", ".")) * 100) };
      const saved = service ? await api.updateService(tenantId, service.id, base) : await api.createService(tenantId, { ...base, is_active: true });
      const configured = mode === "ALL" ? [{ pet_size: "ALL", duration_minutes: Number(minutes), price }] : sizes.filter((size) => rows[size]?.minutes && rows[size]?.price).map((pet_size) => ({ pet_size, duration_minutes: Number(rows[pet_size].minutes), price: rows[pet_size].price.replace(",", ".") }));
      for (const variant of configured) {
        const existing = variants.find((item) => item.pet_size === variant.pet_size);
        if (existing) await api.updateVariant(tenantId, saved.id, existing.id, { price: variant.price, duration_minutes: variant.duration_minutes, is_active: true });
        else await api.createServiceVariant(tenantId, saved.id, { ...variant, is_active: true });
      }
      if (service) for (const existing of variants) {
        const remainsConfigured = configured.some((item) => item.pet_size === existing.pet_size);
        if (!remainsConfigured && existing.is_active) await api.setVariantStatus(tenantId, saved.id, existing.id, false);
      }
      onCreated();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar o serviço."); }
    finally { setBusy(false); }
  }
  return <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4"><section role="dialog" aria-modal="true" className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl"><div className="mb-5 flex justify-between"><h2 className="text-lg font-semibold">{service ? "Editar serviço" : "Novo serviço"}</h2><button aria-label="Fechar" onClick={onClose}>×</button></div><form onSubmit={submit} className="space-y-4">
    <label className="block text-xs font-semibold">Nome<input required maxLength={160} className={field} value={name} onChange={(event) => setName(event.target.value)} /></label><label className="block text-xs font-semibold">Descrição<textarea maxLength={4000} className={field} rows={2} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
    <div className="rounded-xl border border-slate-100 p-4"><p className="text-xs font-semibold">Tabela de preços e duração</p><div className="mt-3 flex gap-4 text-xs"><label className="flex items-center gap-2"><input type="radio" checked={mode === "ALL"} onChange={() => setMode("ALL")} />Preço único</label><label className="flex items-center gap-2"><input type="radio" checked={mode === "SIZES"} onChange={() => setMode("SIZES")} />Por porte</label></div>
      <div className="mt-3 grid grid-cols-2 gap-3"><label className="text-xs">{mode === "ALL" ? "Duração (minutos)" : "Duração base (fallback)"}<input required type="number" min={1} max={1440} className={field} value={minutes} onChange={(event) => setMinutes(event.target.value)} /></label><label className="text-xs">{mode === "ALL" ? "Preço único (R$)" : "Preço base (fallback)"}<input required type="number" min="0" step="0.01" className={field} value={price} onChange={(event) => setPrice(event.target.value)} /></label></div>
      {mode === "SIZES" && <div className="mt-3 space-y-2">{sizes.map((size) => <div key={size} className="grid grid-cols-[1fr_1fr_1fr] items-center gap-2"><span className="text-xs">{sizeLabels[size]}</span><input aria-label={`${sizeLabels[size]} duração`} type="number" min={1} max={1440} placeholder="min" className="rounded-lg border px-2 py-2 text-xs" value={rows[size]?.minutes ?? ""} onChange={(event) => setRows((current) => ({ ...current, [size]: { ...current[size], minutes: event.target.value, price: current[size]?.price ?? "" } }))} /><input aria-label={`${sizeLabels[size]} preço`} type="number" min="0" step="0.01" placeholder="R$" className="rounded-lg border px-2 py-2 text-xs" value={rows[size]?.price ?? ""} onChange={(event) => setRows((current) => ({ ...current, [size]: { ...current[size], price: event.target.value, minutes: current[size]?.minutes ?? "" } }))} /></div>)}<p className="text-[11px] leading-5 text-slate-500">Porte sem valor específico usa o preço e a duração base do serviço.</p></div>}
    </div>{error && <InlineError message={error} />}<div className="flex justify-end gap-2"><button type="button" onClick={onClose} className="rounded-xl border px-4 py-2.5 text-sm">Cancelar</button><button disabled={busy} className="rounded-xl bg-emerald-800 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar serviço"}</button></div></form></section></div>;
}
