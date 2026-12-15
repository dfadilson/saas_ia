"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api, type BreedServiceRule, type Service, type TenantBreed } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const sizes = ["SMALL", "MEDIUM", "LARGE", "GIANT"] as const;
const sizeLabels: Record<string, string> = { SMALL: "Pequeno", MEDIUM: "Médio", LARGE: "Grande", GIANT: "Gigante" };
const speciesLabels: Record<string, string> = { DOG: "Cão", CAT: "Gato", OTHER: "Outro" };
const field = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none transition focus:border-blue-700 disabled:opacity-60";
const rowGrid = "grid gap-3 lg:grid-cols-[minmax(160px,1.2fr)_120px_130px_130px_120px_110px] lg:items-center";

function toPriceInput(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(2) : "";
}

function parsePrice(raw: string): { valid: boolean; value: string | null } {
  const normalized = raw.trim().replace(",", ".");
  if (!normalized) return { valid: true, value: null };
  const parsed = Number(normalized);
  if (!Number.isFinite(parsed) || parsed < 0 || parsed > 99_999_999.99) return { valid: false, value: null };
  return { valid: true, value: parsed.toFixed(2) };
}

function parseMinutes(raw: string): { valid: boolean; value: number | null } {
  if (!raw.trim()) return { valid: true, value: null };
  const parsed = Number(raw);
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 1440) return { valid: false, value: null };
  return { valid: true, value: parsed };
}

function defaultPrice(breed: TenantBreed, service: Service): string {
  const variants = (service.variants ?? []).filter((variant) => variant.is_active);
  const variant = variants.find((item) => item.pet_size === breed.default_size) ?? variants.find((item) => item.pet_size === "ALL");
  const price = variant ? Number(variant.price) : service.price_cents / 100;
  return Number.isFinite(price) ? price.toFixed(2) : "";
}

type RowProps = {
  breed: TenantBreed;
  service: Service;
  rule: BreedServiceRule | undefined;
  canManage: boolean;
  onBreed: (breed: TenantBreed) => void;
  onRule: (breedId: string, rule: BreedServiceRule | null) => void;
};

function GuideRow({ breed, service, rule, canManage, onBreed, onRule }: RowProps) {
  const { tenant } = usePortal();
  const [applicable, setApplicable] = useState(rule?.is_applicable !== false);
  const [price, setPrice] = useState(toPriceInput(rule?.custom_price));
  const [minutes, setMinutes] = useState(rule?.custom_duration_minutes ? String(rule.custom_duration_minutes) : "");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; message: string } | null>(null);
  const disabled = !canManage || saving;

  async function changeSize(next: string) {
    if (!tenant || !canManage) return;
    try {
      onBreed(await api.updateBreed(tenant.tenant_id, breed.id, { default_size: next }));
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível alterar o porte." });
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const parsedPrice = parsePrice(price);
    const parsedMinutes = parseMinutes(minutes);
    if (applicable && (!parsedPrice.valid || !parsedMinutes.valid)) {
      setFeedback({ kind: "error", message: "Informe preço e duração válidos." });
      return;
    }
    setSaving(true);
    setFeedback(null);
    try {
      const notes = rule?.notes_for_ai ?? null;
      if (applicable && parsedPrice.value === null && parsedMinutes.value === null && notes === null) {
        // Nothing specific for this breed: fall back to the service default.
        if (rule) await api.deleteBreedRule(tenant.tenant_id, breed.id, service.id);
        onRule(breed.id, null);
      } else {
        const saved = await api.upsertBreedRule(tenant.tenant_id, breed.id, {
          service_id: service.id,
          is_applicable: applicable,
          custom_price: applicable ? parsedPrice.value : null,
          custom_duration_minutes: applicable ? parsedMinutes.value : null,
          notes_for_ai: notes,
        });
        onRule(breed.id, saved);
      }
      if (!applicable) { setPrice(""); setMinutes(""); }
      setFeedback({ kind: "saved", message: "Salvo." });
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <li className={`border-b border-slate-100 py-3 last:border-b-0 ${breed.is_active ? "" : "opacity-60"}`}>
      <form onSubmit={save} className={rowGrid}>
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-900">{breed.name}</h3>
          <p className="text-[11px] text-slate-500">{speciesLabels[breed.species] ?? "Outro"}</p>
        </div>
        <select aria-label={`Porte de ${breed.name}`} disabled={!canManage} className={`${field} w-full`} value={breed.default_size} onChange={(event) => void changeSize(event.target.value)}>
          {sizes.map((value) => <option key={value} value={value}>{sizeLabels[value]}</option>)}
        </select>
        <input aria-label={`Preço de ${service.name} para ${breed.name}`} type="number" min="0" step="0.01" inputMode="decimal" disabled={disabled || !applicable} className={`${field} w-full`} value={price} onChange={(event) => { setPrice(event.target.value); setFeedback(null); }} placeholder={applicable ? `Padrão ${defaultPrice(breed, service)}` : "—"} />
        <input aria-label={`Duração de ${service.name} para ${breed.name}`} type="number" min="1" max="1440" disabled={disabled || !applicable} className={`${field} w-full`} value={minutes} onChange={(event) => { setMinutes(event.target.value); setFeedback(null); }} placeholder={applicable ? `Padrão ${service.duration_minutes} min` : "—"} />
        <label className="flex items-center gap-2 text-xs text-slate-700">
          <input type="checkbox" disabled={disabled} checked={!applicable} onChange={(event) => { setApplicable(!event.target.checked); setFeedback(null); }} />
          Não se aplica
        </label>
        <div className="flex flex-col items-start gap-1 lg:items-end">
          {canManage ? <button type="submit" disabled={saving} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-900 disabled:cursor-wait disabled:opacity-60">{saving ? "Salvando..." : "Salvar"}</button> : <span className="text-[10px] text-slate-400">Somente leitura</span>}
          <div aria-live="polite" role={feedback?.kind === "error" ? "alert" : "status"} className="min-h-4">
            {feedback && <span className={`text-[10px] font-semibold ${feedback.kind === "saved" ? "text-emerald-700" : "text-rose-700"}`}>{feedback.message}</span>}
          </div>
        </div>
      </form>
    </li>
  );
}

function ServiceDefaults({ service, onChanged }: { service: Service; onChanged: (service: Service) => void }) {
  const { tenant } = usePortal();
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const [price, setPrice] = useState((service.price_cents / 100).toFixed(2));
  const [minutes, setMinutes] = useState(String(service.duration_minutes));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "saved" | "error"; text: string } | null>(null);

  async function persist(patchActive?: boolean) {
    if (!tenant || !canManage) return;
    const parsedPrice = parsePrice(price);
    const parsedMinutes = parseMinutes(minutes);
    if (!parsedPrice.valid || parsedPrice.value === null || !parsedMinutes.valid || parsedMinutes.value === null) {
      setMessage({ kind: "error", text: "Informe preço e duração padrão válidos." });
      return;
    }
    const willBeActive = patchActive ?? service.is_active;
    if (willBeActive && Number(parsedPrice.value) <= 0) {
      setMessage({ kind: "error", text: "Defina um preço padrão maior que zero antes de ativar o serviço." });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      let updated: Partial<Service> = await api.updateService(tenant.tenant_id, service.id, { price_cents: Math.round(Number(parsedPrice.value) * 100), duration_minutes: parsedMinutes.value });
      if (patchActive !== undefined && patchActive !== service.is_active) updated = { ...updated, ...(await api.setServiceStatus(tenant.tenant_id, service.id, patchActive)) };
      onChanged({ ...service, ...updated, variants: service.variants });
      setMessage({ kind: "saved", text: "Serviço atualizado." });
    } catch (cause) {
      setMessage({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível atualizar o serviço." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mb-4 flex flex-col gap-3 rounded-xl border border-slate-100 bg-slate-50 p-3 lg:flex-row lg:items-end">
      <label className="text-[10px] font-bold uppercase tracking-[.12em] text-slate-500">Preço padrão (R$)
        <input type="number" min="0" step="0.01" disabled={!canManage || busy} className={`${field} mt-1 block w-32`} value={price} onChange={(event) => setPrice(event.target.value)} />
      </label>
      <label className="text-[10px] font-bold uppercase tracking-[.12em] text-slate-500">Duração padrão (min)
        <input type="number" min="1" max="1440" disabled={!canManage || busy} className={`${field} mt-1 block w-32`} value={minutes} onChange={(event) => setMinutes(event.target.value)} />
      </label>
      {canManage && <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => void persist()} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">Salvar padrão</button>
        <button type="button" disabled={busy} onClick={() => void persist(!service.is_active)} className={`rounded-lg px-3 py-2 text-xs font-semibold ${service.is_active ? "bg-slate-200 text-slate-700" : "bg-blue-800 text-white"} disabled:opacity-60`}>{service.is_active ? "Desativar serviço" : "Ativar serviço"}</button>
      </div>}
      <p className="text-[11px] leading-5 text-slate-500 lg:flex-1">{service.is_active ? "Serviço ativo: a IA o oferece." : "Serviço inativo: a IA não o oferece até que seja ativado."} Raças sem valor próprio usam o padrão.</p>
      {message && <span role={message.kind === "error" ? "alert" : "status"} className={`text-[11px] font-semibold ${message.kind === "saved" ? "text-emerald-700" : "text-rose-700"}`}>{message.text}</span>}
    </div>
  );
}

export default function PetGuidePage() {
  const { tenant } = usePortal();
  const [breeds, setBreeds] = useState<TenantBreed[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [serviceId, setServiceId] = useState("");
  const [rules, setRules] = useState<BreedServiceRule[]>([]);
  const [rulesFor, setRulesFor] = useState("");
  const [rulesError, setRulesError] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [newBreed, setNewBreed] = useState("");
  const [newSpecies, setNewSpecies] = useState("DOG");
  const [newSize, setNewSize] = useState("SMALL");
  const [newServiceName, setNewServiceName] = useState("");
  const [newServicePrice, setNewServicePrice] = useState("");
  const [newServiceMinutes, setNewServiceMinutes] = useState("60");
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const available = Boolean(tenant && tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pets === true);
  const service = services.find((item) => item.id === serviceId);
  const rulesByBreed = useMemo(() => new Map(rules.map((rule) => [rule.breed_id, rule])), [rules]);

  const loadRules = useCallback(async (nextServiceId: string) => {
    if (!tenant || !nextServiceId) return;
    const id = ++request.current;
    setServiceId(nextServiceId);
    setRules([]);
    setRulesFor("");
    setRulesError("");
    try {
      const rows = await api.breedServiceRules(tenant.tenant_id, nextServiceId);
      if (id !== request.current) return;
      setRules(rows);
      setRulesFor(nextServiceId);
    } catch (cause) {
      if (id !== request.current) return;
      setRulesError(cause instanceof Error ? cause.message : "Não foi possível carregar os valores por raça.");
    }
  }, [tenant]);

  const load = useCallback(async () => {
    if (!tenant || !available) return;
    try {
      const [breedRows, serviceRows] = await Promise.all([api.breeds(tenant.tenant_id), api.services(tenant.tenant_id)]);
      setBreeds(breedRows);
      setServices(serviceRows);
      setError("");
      const first = serviceRows.find((item) => item.is_active) ?? serviceRows[0];
      if (first) await loadRules(first.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar o Guia de Pets.");
    } finally {
      setLoading(false);
    }
  }, [tenant, available, loadRules]);

  // Fetching is an external sync; state changes after the request settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function addBreed(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !newBreed.trim()) return;
    setBusy(true);
    try {
      const created = await api.createBreed(tenant.tenant_id, { name: newBreed.trim(), species: newSpecies, default_size: newSize, coat_type: "SHORT" });
      setBreeds((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name, "pt-BR")));
      setNewBreed("");
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar a raça.");
    } finally { setBusy(false); }
  }

  async function addService(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !newServiceName.trim()) return;
    const price = parsePrice(newServicePrice);
    const minutes = parseMinutes(newServiceMinutes);
    if (!price.valid || price.value === null || Number(price.value) <= 0 || !minutes.valid || minutes.value === null) {
      setError("Informe preço (maior que zero) e duração para o novo serviço.");
      return;
    }
    setBusy(true);
    try {
      const created = await api.createService(tenant.tenant_id, { name: newServiceName.trim(), duration_minutes: minutes.value, price_cents: Math.round(Number(price.value) * 100), is_active: true });
      setServices((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name, "pt-BR")));
      setNewServiceName(""); setNewServicePrice("");
      setError("");
      await loadRules(created.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar o serviço.");
    } finally { setBusy(false); }
  }

  if (!tenant || !available) return <><PageTitle eyebrow="Cadastro de pets" title="Guia de Pets" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">O Guia de Pets requer a vertical Pet Shop e o módulo de pets ativo.</p></Panel></>;

  const normalized = search.toLocaleLowerCase("pt-BR");
  const filtered = breeds.filter((breed) => breed.name.toLocaleLowerCase("pt-BR").includes(normalized));
  const ready = service && rulesFor === service.id;

  return <>
    <PageTitle eyebrow="Cadastro de pets" title="Guia de Pets" description="Defina, para cada serviço, o preço e a duração por raça, ou marque que não se aplica. A IA usa esta tabela para orçar e agendar." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Serviços e raças" subtitle="Escolha um serviço e preencha os valores de cada raça.">
      {loading ? <LoadingRows /> : <>
        <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Serviços">
          {services.map((item) => <button key={item.id} type="button" role="tab" aria-selected={item.id === serviceId} onClick={() => void loadRules(item.id)} className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${item.id === serviceId ? "border-blue-800 bg-blue-50 text-blue-800" : "border-slate-200 bg-white text-slate-600"} ${item.is_active ? "" : "opacity-60"}`}>{item.name}{item.is_active ? "" : " (inativo)"}</button>)}
        </div>
        {canManage && <form onSubmit={addService} className="mb-4 flex flex-wrap items-end gap-2 rounded-xl border border-slate-100 p-3">
          <input required aria-label="Nome do novo serviço" maxLength={160} className={field} placeholder="Novo serviço (ex.: Banho e tosa)" value={newServiceName} onChange={(event) => setNewServiceName(event.target.value)} />
          <input required aria-label="Preço padrão do novo serviço" type="number" min="0" step="0.01" className={`${field} w-28`} placeholder="Preço R$" value={newServicePrice} onChange={(event) => setNewServicePrice(event.target.value)} />
          <input required aria-label="Duração padrão do novo serviço" type="number" min="1" max="1440" className={`${field} w-24`} placeholder="Minutos" value={newServiceMinutes} onChange={(event) => setNewServiceMinutes(event.target.value)} />
          <button disabled={busy} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">＋ Serviço</button>
          <span className="text-[11px] text-slate-500">O novo serviço aparece para todas as raças.</span>
        </form>}
        {!service ? <p className="py-8 text-center text-sm text-slate-500">Nenhum serviço cadastrado.</p> : <>
          <ServiceDefaults key={`${service.id}:${service.price_cents}:${service.duration_minutes}:${service.is_active}`} service={service} onChanged={(next) => setServices((current) => current.map((item) => item.id === next.id ? next : item))} />
          <div className="mb-4 flex flex-col gap-3 xl:flex-row xl:items-start">
            <input aria-label="Buscar raça" className={`${field} min-w-0 xl:max-w-xs`} placeholder="Buscar raça..." value={search} onChange={(event) => setSearch(event.target.value)} />
            {canManage && <form onSubmit={addBreed} className="flex flex-wrap gap-2">
              <input required aria-label="Nome da nova raça" className={field} placeholder="Nova raça" value={newBreed} onChange={(event) => setNewBreed(event.target.value)} />
              <select aria-label="Espécie" className={field} value={newSpecies} onChange={(event) => setNewSpecies(event.target.value)}><option value="DOG">Cão</option><option value="CAT">Gato</option><option value="OTHER">Outro</option></select>
              <select aria-label="Porte padrão" className={field} value={newSize} onChange={(event) => setNewSize(event.target.value)}>{sizes.map((value) => <option key={value} value={value}>{sizeLabels[value]}</option>)}</select>
              <button disabled={busy} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">＋ Raça</button>
            </form>}
          </div>
          {!ready ? (
            <div className="rounded-xl border border-slate-100 bg-slate-50 p-6 text-center">
              {rulesError ? <><p role="alert" className="text-sm text-rose-700">{rulesError}</p><button type="button" onClick={() => void loadRules(service.id)} className="mt-3 rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white">Tentar novamente</button></> : <LoadingRows label="Carregando valores por raça..." />}
            </div>
          ) : filtered.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Nenhuma raça encontrada.</p> : <>
            <div className={`hidden px-1 pb-2 text-[10px] font-bold uppercase tracking-[.12em] text-slate-400 lg:grid ${rowGrid}`}>
              <span>Raça</span><span>Porte</span><span>Preço (R$)</span><span>Duração (min)</span><span>Aplicável</span><span className="text-right">Salvar</span>
            </div>
            <ul>
              {filtered.map((breed) => <GuideRow key={`${breed.id}:${service.id}`} breed={breed} service={service} rule={rulesByBreed.get(breed.id)} canManage={canManage}
                onBreed={(updated) => setBreeds((current) => current.map((item) => item.id === updated.id ? updated : item))}
                onRule={(breedId, rule) => setRules((current) => [...current.filter((item) => item.breed_id !== breedId), ...(rule ? [rule] : [])])} />)}
            </ul>
          </>}
        </>}
      </>}
    </Panel>
  </>;
}
