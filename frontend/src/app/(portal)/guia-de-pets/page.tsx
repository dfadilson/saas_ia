"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { api, type BreedServiceRule, type Service, type TenantBreed } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const sizes = ["SMALL", "MEDIUM", "LARGE", "GIANT"] as const;
const sizeLabels: Record<string, string> = { SMALL: "Pequeno", MEDIUM: "Médio", LARGE: "Grande", GIANT: "Gigante" };
const speciesLabels: Record<string, string> = { DOG: "Cão", CAT: "Gato", OTHER: "Outro" };
const field = "rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs outline-none transition focus:border-blue-700 disabled:bg-slate-50 disabled:opacity-60";
const addField = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none transition focus:border-blue-700 disabled:opacity-60";

type Cell = { price: string; minutes: string; na: boolean };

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

function fallbackPrice(breed: TenantBreed, service: Service): string {
  const variants = (service.variants ?? []).filter((variant) => variant.is_active);
  const variant = variants.find((item) => item.pet_size === breed.default_size) ?? variants.find((item) => item.pet_size === "ALL");
  const price = variant ? Number(variant.price) : service.price_cents / 100;
  return Number.isFinite(price) ? price.toFixed(2) : "";
}

const ruleKey = (breedId: string, serviceId: string) => `${breedId}:${serviceId}`;
const cellFromRule = (rule: BreedServiceRule | undefined): Cell => ({
  price: toPriceInput(rule?.custom_price),
  minutes: rule?.custom_duration_minutes ? String(rule.custom_duration_minutes) : "",
  na: rule?.is_applicable === false,
});

type Feedback = { kind: "saved" | "error"; message: string } | null;

function RowStatus({ feedback }: { feedback: Feedback }) {
  return <div aria-live="polite" role={feedback?.kind === "error" ? "alert" : "status"} className="min-h-3.5">
    {feedback && <span className={`text-[10px] font-semibold ${feedback.kind === "saved" ? "text-emerald-700" : "text-rose-700"}`}>{feedback.message}</span>}
  </div>;
}

function DefaultsRow({ services, canManage, onService }: { services: Service[]; canManage: boolean; onService: (service: Service) => void }) {
  const { tenant } = usePortal();
  const [values, setValues] = useState<Record<string, { price: string; minutes: string }>>(() => Object.fromEntries(services.map((item) => [item.id, { price: (item.price_cents / 100).toFixed(2), minutes: String(item.duration_minutes) }])));
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function save() {
    if (!tenant || !canManage) return;
    setBusy(true);
    setFeedback(null);
    try {
      for (const service of services) {
        const current = values[service.id];
        const price = parsePrice(current.price);
        const minutes = parseMinutes(current.minutes);
        if (!price.valid || price.value === null || !minutes.valid || minutes.value === null) throw new Error(`Valores inválidos em ${service.name}.`);
        const cents = Math.round(Number(price.value) * 100);
        if (service.is_active && cents <= 0) throw new Error(`${service.name} está ativo: o preço padrão precisa ser maior que zero.`);
        if (cents === service.price_cents && minutes.value === service.duration_minutes) continue;
        const saved = await api.updateService(tenant.tenant_id, service.id, { price_cents: cents, duration_minutes: minutes.value });
        onService({ ...service, ...saved, variants: service.variants });
      }
      setFeedback({ kind: "saved", message: "Padrões salvos." });
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  return <tr className="border-b border-slate-200 bg-slate-50">
    <th scope="row" className="sticky left-0 z-10 bg-slate-50 px-3 py-2 text-left align-top">
      <p className="text-xs font-bold text-slate-800">Padrão do serviço</p>
      <p className="text-[10px] font-normal text-slate-500">Vale para raças sem valor próprio</p>
      {canManage && <button type="button" disabled={busy} onClick={() => void save()} className="mt-1 rounded-lg bg-blue-800 px-2.5 py-1 text-[11px] font-semibold text-white disabled:opacity-60">{busy ? "Salvando..." : "Salvar padrões"}</button>}
      <RowStatus feedback={feedback} />
    </th>
    {services.map((service) => <td key={service.id} colSpan={3} className="border-l border-slate-200 px-2 py-2">
      <div className="flex items-center gap-1.5">
        <input aria-label={`Preço padrão de ${service.name}`} type="number" min="0" step="0.01" disabled={!canManage || busy} className={`${field} w-20`} value={values[service.id]?.price ?? ""} onChange={(event) => setValues((current) => ({ ...current, [service.id]: { ...current[service.id], price: event.target.value } }))} />
        <input aria-label={`Duração padrão de ${service.name}`} type="number" min="1" max="1440" disabled={!canManage || busy} className={`${field} w-16`} value={values[service.id]?.minutes ?? ""} onChange={(event) => setValues((current) => ({ ...current, [service.id]: { ...current[service.id], minutes: event.target.value } }))} />
      </div>
    </td>)}
  </tr>;
}

type BreedRowProps = {
  breed: TenantBreed;
  services: Service[];
  rules: Map<string, BreedServiceRule>;
  canManage: boolean;
  onBreed: (breed: TenantBreed) => void;
  onRule: (breedId: string, serviceId: string, rule: BreedServiceRule | null) => void;
};

function BreedRow({ breed, services, rules, canManage, onBreed, onRule }: BreedRowProps) {
  const { tenant } = usePortal();
  const [cells, setCells] = useState<Record<string, Cell>>(() => Object.fromEntries(services.map((service) => [service.id, cellFromRule(rules.get(ruleKey(breed.id, service.id)))])));
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  function patch(serviceId: string, change: Partial<Cell>) {
    setCells((current) => ({ ...current, [serviceId]: { ...(current[serviceId] ?? { price: "", minutes: "", na: false }), ...change } }));
    setFeedback(null);
  }

  async function changeSize(next: string) {
    if (!tenant || !canManage) return;
    try {
      onBreed(await api.updateBreed(tenant.tenant_id, breed.id, { default_size: next }));
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível alterar o porte." });
    }
  }

  async function save() {
    if (!tenant || !canManage) return;
    setBusy(true);
    setFeedback(null);
    try {
      for (const service of services) {
        const cell = cells[service.id] ?? { price: "", minutes: "", na: false };
        const rule = rules.get(ruleKey(breed.id, service.id));
        if (cell.na) {
          if (rule?.is_applicable !== false) onRule(breed.id, service.id, await api.upsertBreedRule(tenant.tenant_id, breed.id, { service_id: service.id, is_applicable: false, notes_for_ai: rule?.notes_for_ai ?? null }));
          continue;
        }
        const price = parsePrice(cell.price);
        const minutes = parseMinutes(cell.minutes);
        if (!price.valid || !minutes.valid) throw new Error(`Valores inválidos em ${service.name}.`);
        const notes = rule?.notes_for_ai ?? null;
        if (price.value === null && minutes.value === null && notes === null) {
          if (rule) { await api.deleteBreedRule(tenant.tenant_id, breed.id, service.id); onRule(breed.id, service.id, null); }
          continue;
        }
        const unchanged = rule && rule.is_applicable !== false && toPriceInput(rule.custom_price) === (price.value ?? "") && (rule.custom_duration_minutes ?? null) === minutes.value;
        if (unchanged) continue;
        onRule(breed.id, service.id, await api.upsertBreedRule(tenant.tenant_id, breed.id, { service_id: service.id, is_applicable: true, custom_price: price.value, custom_duration_minutes: minutes.value, notes_for_ai: notes }));
      }
      setFeedback({ kind: "saved", message: "Salvo." });
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  const disabled = !canManage || busy;
  return <tr className={`border-b border-slate-100 ${breed.is_active ? "" : "opacity-60"}`}>
    <th scope="row" className="sticky left-0 z-10 bg-white px-3 py-2 text-left align-top">
      <p className="text-sm font-semibold text-slate-900">{breed.name}</p>
      <div className="mt-1 flex items-center gap-1.5">
        <span className="text-[10px] font-normal text-slate-500">{speciesLabels[breed.species] ?? "Outro"}</span>
        <select aria-label={`Porte de ${breed.name}`} disabled={!canManage} className={`${field} py-0.5 text-[11px] font-normal`} value={breed.default_size} onChange={(event) => void changeSize(event.target.value)}>
          {sizes.map((value) => <option key={value} value={value}>{sizeLabels[value]}</option>)}
        </select>
      </div>
      {canManage && <button type="button" disabled={busy} onClick={() => void save()} className="mt-1 rounded-lg bg-blue-800 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-blue-900 disabled:opacity-60">{busy ? "Salvando..." : "Salvar"}</button>}
      <RowStatus feedback={feedback} />
    </th>
    {services.map((service) => {
      const cell = cells[service.id] ?? { price: "", minutes: "", na: false };
      return <td key={service.id} colSpan={3} className="border-l border-slate-100 px-2 py-2 align-top">
        <div className="flex items-center gap-1.5">
          <input aria-label={`Preço de ${service.name} para ${breed.name}`} type="number" min="0" step="0.01" inputMode="decimal" disabled={disabled || cell.na} className={`${field} w-20`} value={cell.price} onChange={(event) => patch(service.id, { price: event.target.value })} placeholder={cell.na ? "—" : fallbackPrice(breed, service)} />
          <input aria-label={`Duração de ${service.name} para ${breed.name}`} type="number" min="1" max="1440" disabled={disabled || cell.na} className={`${field} w-16`} value={cell.minutes} onChange={(event) => patch(service.id, { minutes: event.target.value })} placeholder={cell.na ? "—" : String(service.duration_minutes)} />
          <label className="flex items-center gap-1 text-[10px] text-slate-600" title="Não se aplica a esta raça">
            <input type="checkbox" aria-label={`${service.name} não se aplica a ${breed.name}`} disabled={disabled} checked={cell.na} onChange={(event) => patch(service.id, { na: event.target.checked })} />N/A
          </label>
        </div>
      </td>;
    })}
  </tr>;
}

export default function PetGuidePage() {
  const { tenant } = usePortal();
  const [breeds, setBreeds] = useState<TenantBreed[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [rules, setRules] = useState<BreedServiceRule[]>([]);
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
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const available = Boolean(tenant && tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pets === true);
  const rulesMap = useMemo(() => new Map(rules.map((rule) => [ruleKey(rule.breed_id, rule.service_id), rule])), [rules]);

  const load = useCallback(async () => {
    if (!tenant || !available) return;
    try {
      const [breedRows, serviceRows, ruleRows] = await Promise.all([api.breeds(tenant.tenant_id), api.services(tenant.tenant_id), api.allBreedRules(tenant.tenant_id)]);
      setBreeds(breedRows);
      setServices(serviceRows);
      setRules(ruleRows);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar o Guia de Pets.");
    } finally {
      setLoading(false);
    }
  }, [tenant, available]);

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
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar o serviço.");
    } finally { setBusy(false); }
  }

  async function toggleService(service: Service) {
    if (!tenant || !canManage) return;
    if (!service.is_active && service.price_cents <= 0) {
      setError(`Defina e salve um preço padrão maior que zero em "${service.name}" antes de ativar.`);
      return;
    }
    try {
      const saved = await api.setServiceStatus(tenant.tenant_id, service.id, !service.is_active);
      setServices((current) => current.map((item) => item.id === service.id ? { ...item, ...saved } : item));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível alterar o serviço.");
    }
  }

  if (!tenant || !available) return <><PageTitle eyebrow="Cadastro de pets" title="Guia de Pets" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">O Guia de Pets requer a vertical Pet Shop e o módulo de pets ativo.</p></Panel></>;

  const normalized = search.toLocaleLowerCase("pt-BR");
  const filtered = breeds.filter((breed) => breed.name.toLocaleLowerCase("pt-BR").includes(normalized));
  // Remount rows when the set of services or their defaults change so placeholders and cells stay in sync.
  const servicesKey = services.map((item) => `${item.id}:${item.price_cents}:${item.duration_minutes}`).join("|");

  return <>
    <PageTitle eyebrow="Cadastro de pets" title="Guia de Pets" description="Cada serviço é uma coluna, com preço e tempo por raça. Marque N/A quando o serviço não se aplica. A IA usa esta tabela para informar valor e tempo ao cliente." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Serviços e raças" subtitle="Campos vazios usam o padrão do serviço. Salve cada raça na própria linha.">
      {loading ? <LoadingRows /> : <>
        <div className="mb-4 flex flex-col gap-3 xl:flex-row xl:flex-wrap xl:items-start">
          <input aria-label="Buscar raça" className={`${addField} min-w-0 xl:w-56`} placeholder="Buscar raça..." value={search} onChange={(event) => setSearch(event.target.value)} />
          {canManage && <form onSubmit={addBreed} className="flex flex-wrap gap-2">
            <input required aria-label="Nome da nova raça" className={addField} placeholder="Nova raça" value={newBreed} onChange={(event) => setNewBreed(event.target.value)} />
            <select aria-label="Espécie" className={addField} value={newSpecies} onChange={(event) => setNewSpecies(event.target.value)}><option value="DOG">Cão</option><option value="CAT">Gato</option><option value="OTHER">Outro</option></select>
            <select aria-label="Porte padrão" className={addField} value={newSize} onChange={(event) => setNewSize(event.target.value)}>{sizes.map((value) => <option key={value} value={value}>{sizeLabels[value]}</option>)}</select>
            <button disabled={busy} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">＋ Raça</button>
          </form>}
          {canManage && <form onSubmit={addService} className="flex flex-wrap gap-2">
            <input required aria-label="Nome do novo serviço" maxLength={160} className={addField} placeholder="Novo serviço" value={newServiceName} onChange={(event) => setNewServiceName(event.target.value)} />
            <input required aria-label="Preço padrão do novo serviço" type="number" min="0" step="0.01" className={`${addField} w-28`} placeholder="Preço R$" value={newServicePrice} onChange={(event) => setNewServicePrice(event.target.value)} />
            <input required aria-label="Duração padrão do novo serviço" type="number" min="1" max="1440" className={`${addField} w-24`} placeholder="Minutos" value={newServiceMinutes} onChange={(event) => setNewServiceMinutes(event.target.value)} />
            <button disabled={busy} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">＋ Serviço</button>
          </form>}
        </div>
        {services.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Nenhum serviço cadastrado. Adicione o primeiro acima.</p> : filtered.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Nenhuma raça encontrada.</p> : (
          <div className="overflow-x-auto rounded-xl border border-slate-100">
            <table className="w-max min-w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-slate-200">
                  <th className="sticky left-0 z-10 bg-white px-3 py-2 text-[10px] font-bold uppercase tracking-[.12em] text-slate-400" rowSpan={2}>Raça</th>
                  {services.map((service) => <th key={service.id} colSpan={3} className={`border-l border-slate-200 px-2 pt-2 text-left ${service.is_active ? "" : "opacity-60"}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-900">{service.name}</span>
                      {canManage ? <button type="button" onClick={() => void toggleService(service)} className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${service.is_active ? "bg-blue-50 text-blue-800" : "bg-slate-100 text-slate-500"}`}>{service.is_active ? "Ativo" : "Inativo"}</button> : <span className="text-[10px] text-slate-500">{service.is_active ? "Ativo" : "Inativo"}</span>}
                    </div>
                  </th>)}
                </tr>
                <tr className="border-b border-slate-200 text-[10px] font-bold uppercase tracking-[.1em] text-slate-400">
                  {services.map((service) => <th key={service.id} colSpan={3} className="border-l border-slate-200 px-2 pb-2 text-left"><span className="inline-block w-20">Preço R$</span><span className="inline-block w-16">Tempo</span><span>N/A</span></th>)}
                </tr>
              </thead>
              <tbody>
                <DefaultsRow key={`defaults:${servicesKey}`} services={services} canManage={canManage} onService={(next) => setServices((current) => current.map((item) => item.id === next.id ? next : item))} />
                {filtered.map((breed) => <BreedRow key={`${breed.id}:${servicesKey}`} breed={breed} services={services} rules={rulesMap} canManage={canManage}
                  onBreed={(updated) => setBreeds((current) => current.map((item) => item.id === updated.id ? updated : item))}
                  onRule={(breedId, serviceId, rule) => setRules((current) => [...current.filter((item) => !(item.breed_id === breedId && item.service_id === serviceId)), ...(rule ? [rule] : [])])} />)}
              </tbody>
            </table>
          </div>
        )}
      </>}
    </Panel>
  </>;
}
