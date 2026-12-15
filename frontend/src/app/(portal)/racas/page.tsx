"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api, type BreedServiceRule, type Service, type TenantBreed } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const sizes = ["SMALL", "MEDIUM", "LARGE", "GIANT"] as const;
const coats = ["SHORT", "MEDIUM", "LONG", "DOUBLE_COAT"] as const;
const sizeLabels: Record<string, string> = { SMALL: "Pequeno", MEDIUM: "Médio", LARGE: "Grande", GIANT: "Gigante" };
const coatLabels: Record<string, string> = { SHORT: "Curta", MEDIUM: "Média", LONG: "Longa", DOUBLE_COAT: "Dupla" };
const speciesLabels: Record<string, string> = { DOG: "Cão", CAT: "Gato", OTHER: "Outro" };
const field = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none transition focus:border-blue-700";
const rowGrid = "grid gap-3 lg:grid-cols-[minmax(170px,1.15fr)_120px_120px_minmax(170px,1.4fr)_140px_120px] lg:items-start";

function toPriceInput(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(2) : "";
}

function suggestedPrice(breed: TenantBreed, service: Service | undefined): string {
  if (!service) return "";
  const variants = (service.variants ?? []).filter((variant) => variant.is_active);
  const variant = variants.find((item) => item.pet_size === breed.default_size) ?? variants.find((item) => item.pet_size === "ALL");
  const price = variant ? Number(variant.price) : service.price_cents / 100;
  return Number.isFinite(price) ? price.toFixed(2) : "";
}

function parsePrice(raw: string): { valid: boolean; value: string | null } {
  const normalized = raw.trim().replace(",", ".");
  if (!normalized) return { valid: true, value: null };
  const parsed = Number(normalized);
  if (!Number.isFinite(parsed) || parsed < 0 || parsed > 99_999_999.99) return { valid: false, value: null };
  return { valid: true, value: parsed.toFixed(2) };
}

type RowProps = {
  breed: TenantBreed;
  service: Service | undefined;
  serviceId: string;
  existingRule: BreedServiceRule | undefined;
  canManage: boolean;
  onSaved: (breed: TenantBreed, ruleUpdate?: { serviceId: string; rule: BreedServiceRule | null }) => void;
};

function BreedRow({ breed, service, serviceId, existingRule, canManage, onSaved }: RowProps) {
  const { tenant } = usePortal();
  const [size, setSize] = useState(breed.default_size);
  const [coat, setCoat] = useState(breed.coat_type);
  const [notes, setNotes] = useState(breed.notes ?? "");
  const [price, setPrice] = useState(() => existingRule && existingRule.custom_price !== null ? toPriceInput(existingRule.custom_price) : suggestedPrice(breed, service));
  const [saving, setSaving] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; message: string } | null>(null);
  const hasSavedPrice = Boolean(existingRule && existingRule.custom_price !== null);
  const disabled = !canManage || saving;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const parsedPrice = parsePrice(price);
    if (serviceId && !parsedPrice.valid) {
      setFeedback({ kind: "error", message: "Informe um preço válido em reais." });
      return;
    }
    setSaving(true);
    setFeedback(null);
    try {
      const updatedBreed = await api.updateBreed(tenant.tenant_id, breed.id, {
        default_size: size,
        coat_type: coat,
        notes: notes.trim() || null,
      });
      if (serviceId) {
        const customPrice = parsedPrice.value;
        const duration = existingRule?.custom_duration_minutes ?? null;
        const aiNotes = existingRule?.notes_for_ai ?? null;
        if (customPrice === null && duration === null && aiNotes === null) {
          if (existingRule) await api.deleteBreedRule(tenant.tenant_id, breed.id, serviceId);
          setPrice("");
          onSaved(updatedBreed, { serviceId, rule: null });
        } else {
          const savedRule = await api.upsertBreedRule(tenant.tenant_id, breed.id, {
            service_id: serviceId,
            custom_duration_minutes: duration,
            custom_price: customPrice,
            notes_for_ai: aiNotes,
          });
          setPrice(customPrice ?? "");
          onSaved(updatedBreed, { serviceId, rule: savedRule });
        }
      } else {
        setPrice("");
        onSaved(updatedBreed);
      }
      setFeedback({ kind: "saved", message: "Salvo com sucesso." });
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível salvar esta raça." });
    } finally {
      setSaving(false);
    }
  }

  async function toggleStatus() {
    if (!tenant || !canManage) return;
    setToggling(true);
    setFeedback(null);
    try {
      const updatedBreed = await api.updateBreed(tenant.tenant_id, breed.id, { is_active: !breed.is_active });
      onSaved(updatedBreed);
    } catch (cause) {
      setFeedback({ kind: "error", message: cause instanceof Error ? cause.message : "Não foi possível atualizar o status da raça." });
    } finally {
      setToggling(false);
    }
  }

  return (
    <li className={`border-b border-slate-100 last:border-b-0 ${breed.is_active ? "" : "opacity-70"}`}>
      <form onSubmit={handleSubmit} className={rowGrid}>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-900">{breed.name}</h2>
            <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${breed.is_active ? "bg-blue-50 text-blue-800" : "bg-slate-100 text-slate-500"}`}>{breed.is_active ? "Ativa" : "Inativa"}</span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">{speciesLabels[breed.species] ?? "Outro"}</p>
          {canManage && <button type="button" onClick={() => void toggleStatus()} disabled={toggling} className="mt-1 text-[11px] font-semibold text-blue-800 hover:underline disabled:opacity-50">{toggling ? "Atualizando..." : breed.is_active ? "Desativar" : "Ativar"}</button>}
        </div>
        <div>
          <span className="mb-1 block text-[10px] font-semibold text-slate-500 lg:hidden">Porte</span>
          <select aria-label={`Porte de ${breed.name}`} disabled={disabled} className={`${field} w-full`} value={size} onChange={(event) => { setSize(event.target.value); setFeedback(null); }}>
            {sizes.map((value) => <option key={value} value={value}>{sizeLabels[value]}</option>)}
          </select>
        </div>
        <div>
          <span className="mb-1 block text-[10px] font-semibold text-slate-500 lg:hidden">Pelagem</span>
          <select aria-label={`Pelagem de ${breed.name}`} disabled={disabled} className={`${field} w-full`} value={coat} onChange={(event) => { setCoat(event.target.value); setFeedback(null); }}>
            {coats.map((value) => <option key={value} value={value}>{coatLabels[value]}</option>)}
          </select>
        </div>
        <div>
          <span className="mb-1 block text-[10px] font-semibold text-slate-500 lg:hidden">Observações</span>
          <textarea aria-label={`Observações de ${breed.name}`} maxLength={2000} rows={2} disabled={disabled} className={`${field} w-full resize-y`} value={notes} onChange={(event) => { setNotes(event.target.value); setFeedback(null); }} placeholder="Observações do estabelecimento" />
        </div>
        <div>
          <span className="mb-1 block text-[10px] font-semibold text-slate-500 lg:hidden">Preço (R$)</span>
          {serviceId
            ? <input aria-label={`Preço de ${breed.name}`} type="number" min="0" step="0.01" inputMode="decimal" disabled={disabled} className={`${field} w-full`} value={price} onChange={(event) => { setPrice(event.target.value); setFeedback(null); }} placeholder="0,00" />
            : <input aria-label={`Preço de ${breed.name} indisponível`} disabled className={`${field} w-full`} value="" placeholder="—" readOnly />}
          <p className="mt-1 text-[10px] text-slate-400">{!serviceId ? "Cadastre um serviço para definir preços." : price.trim() === "" ? "Sem preço específico · usa o catálogo por porte" : hasSavedPrice ? "Preço salvo · editável" : "Sugestão inicial editável"}</p>
        </div>
        <div className="flex flex-col items-start gap-1 lg:items-end">
          {canManage ? <button type="submit" disabled={saving} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white transition hover:bg-blue-900 disabled:cursor-wait disabled:opacity-60">{saving ? "Salvando..." : "Salvar"}</button> : <span className="text-[10px] text-slate-400">Somente leitura</span>}
          <div aria-live="polite" role={feedback?.kind === "error" ? "alert" : "status"} className="min-h-4 text-left lg:text-right">
            {feedback && <span className={`text-[10px] font-semibold ${feedback.kind === "saved" ? "text-emerald-700" : "text-rose-700"}`}>{feedback.message}</span>}
          </div>
        </div>
      </form>
    </li>
  );
}

export default function BreedsPage() {
  const { tenant } = usePortal();
  const [breeds, setBreeds] = useState<TenantBreed[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [serviceId, setServiceId] = useState("");
  const [rules, setRules] = useState<BreedServiceRule[]>([]);
  const [rulesForService, setRulesForService] = useState("");
  const [rulesLoading, setRulesLoading] = useState(false);
  const [rulesError, setRulesError] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [newName, setNewName] = useState("");
  const [newSize, setNewSize] = useState("SMALL");
  const [newCoat, setNewCoat] = useState("SHORT");
  const [newSpecies, setNewSpecies] = useState("DOG");
  const [creating, setCreating] = useState(false);
  const serviceRequest = useRef(0);
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const rulesReady = !serviceId || (rulesForService === serviceId && !rulesLoading);
  const selectedService = services.find((service) => service.id === serviceId);
  const rulesByBreed = useMemo(() => {
    const map = new Map<string, BreedServiceRule>();
    for (const rule of rules) map.set(rule.breed_id, rule);
    return map;
  }, [rules]);

  const load = useCallback(async () => {
    if (!tenant || tenant.vertical_type !== "PETSHOP" || tenant.enabled_modules.pets !== true) return;
    try {
      const [breedRows, serviceRows] = await Promise.all([api.breeds(tenant.tenant_id), api.services(tenant.tenant_id)]);
      setBreeds(breedRows);
      setServices(serviceRows);
      const preferred = serviceRows.find((service) => service.is_active) ?? serviceRows[0];
      if (preferred) {
        try {
          const ruleRows = await api.breedServiceRules(tenant.tenant_id, preferred.id);
          setRules(ruleRows);
          setRulesForService(preferred.id);
          setRulesError("");
        } catch (cause) {
          setRules([]);
          setRulesForService("");
          setRulesError(cause instanceof Error ? cause.message : "Não foi possível carregar os preços por raça.");
        }
        setServiceId(preferred.id);
      } else {
        setServiceId("");
        setRules([]);
        setRulesForService("");
        setRulesError("");
      }
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar o guia de raças.");
    } finally {
      setLoading(false);
    }
  }, [tenant]);

  // Fetching is an external sync; state changes after the request settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function changeService(nextServiceId: string) {
    if (!tenant || !nextServiceId) return;
    const requestId = ++serviceRequest.current;
    setServiceId(nextServiceId);
    setRules([]);
    setRulesForService("");
    setRulesError("");
    setRulesLoading(true);
    try {
      const ruleRows = await api.breedServiceRules(tenant.tenant_id, nextServiceId);
      if (requestId !== serviceRequest.current) return;
      setRules(ruleRows);
      setRulesForService(nextServiceId);
    } catch (cause) {
      if (requestId !== serviceRequest.current) return;
      setRulesError(cause instanceof Error ? cause.message : "Não foi possível carregar os preços por raça.");
    } finally {
      if (requestId === serviceRequest.current) setRulesLoading(false);
    }
  }

  function handleSaved(updatedBreed: TenantBreed, ruleUpdate?: { serviceId: string; rule: BreedServiceRule | null }) {
    setBreeds((current) => current.map((breed) => (breed.id === updatedBreed.id ? updatedBreed : breed)));
    if (!ruleUpdate) return;
    setRules((current) => [
      ...current.filter((rule) => !(rule.breed_id === updatedBreed.id && rule.service_id === ruleUpdate.serviceId)),
      ...(ruleUpdate.rule ? [ruleUpdate.rule] : []),
    ]);
  }

  async function addBreed(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !newName.trim()) return;
    setCreating(true);
    setError("");
    try {
      const created = await api.createBreed(tenant.tenant_id, { name: newName.trim(), default_size: newSize, coat_type: newCoat, species: newSpecies });
      setBreeds((current) => [...current, created].sort((left, right) => left.name.localeCompare(right.name, "pt-BR")));
      setNewName("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar a raça.");
    } finally {
      setCreating(false);
    }
  }

  const normalizedSearch = search.toLocaleLowerCase("pt-BR");
  const filtered = breeds.filter((breed) => breed.name.toLocaleLowerCase("pt-BR").includes(normalizedSearch));

  if (!tenant || tenant.vertical_type !== "PETSHOP" || tenant.enabled_modules.pets !== true) return <><PageTitle eyebrow="Cadastro de pets" title="Guia de raças" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">O Guia de raças requer a vertical Pet Shop e o módulo de pets ativo.</p></Panel></>;

  return <>
    <PageTitle eyebrow="Cadastro de pets" title="Guia de raças" description="Revise portes, pelagens, observações e preços por raça. Os valores sugeridos são editáveis." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Raças deste estabelecimento" subtitle="Cada raça tem sua própria linha: ajuste os campos e salve sem sair da página.">
      {services.length > 0 && (
        <div className="mb-4 flex flex-col gap-2 rounded-xl border border-slate-100 bg-slate-50 p-3 sm:flex-row sm:items-end">
          <label className="text-[10px] font-bold uppercase tracking-[.12em] text-slate-500">Serviço para preços
            <select aria-label="Serviço para preços por raça" className={`${field} mt-1 w-full sm:w-72`} value={serviceId} disabled={loading || rulesLoading} onChange={(event) => { const next = event.target.value; if (next) void changeService(next); }}>
              {services.map((service) => <option key={service.id} value={service.id}>{service.name}{service.is_active ? "" : " (inativo)"}</option>)}
            </select>
          </label>
          <p className="text-[11px] leading-5 text-slate-500 sm:pb-1">A sugestão considera o porte da raça e o catálogo do serviço. Ajuste o valor antes de salvar; a alteração vale para a raça e o serviço selecionados.</p>
        </div>
      )}
      <div className="mb-4 flex flex-col gap-3 xl:flex-row xl:items-start">
        <input aria-label="Buscar raça" className={`${field} min-w-0 xl:max-w-xs`} placeholder="Buscar raça..." value={search} onChange={(event) => setSearch(event.target.value)} />
        {canManage && <form onSubmit={addBreed} className="flex flex-wrap gap-2">
          <input required aria-label="Nome da nova raça" className={field} placeholder="Nova raça" value={newName} onChange={(event) => setNewName(event.target.value)} />
          <select aria-label="Espécie" className={field} value={newSpecies} onChange={(event) => setNewSpecies(event.target.value)}><option value="DOG">Cão</option><option value="CAT">Gato</option><option value="OTHER">Outro</option></select>
          <select aria-label="Porte padrão" className={field} value={newSize} onChange={(event) => setNewSize(event.target.value)}>{sizes.map((value) => <option key={value} value={value}>{sizeLabels[value]}</option>)}</select>
          <select aria-label="Pelagem" className={field} value={newCoat} onChange={(event) => setNewCoat(event.target.value)}>{coats.map((value) => <option key={value} value={value}>{coatLabels[value]}</option>)}</select>
          <button disabled={creating} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white disabled:cursor-wait disabled:opacity-60">{creating ? "Adicionando..." : "＋ Raça"}</button>
        </form>}
      </div>
      {loading ? <LoadingRows /> : !rulesReady ? (
        <div className="rounded-xl border border-slate-100 bg-slate-50 p-6 text-center">
          {rulesError ? <>
            <p role="alert" className="text-sm text-rose-700">{rulesError}</p>
            <button type="button" onClick={() => { if (serviceId) void changeService(serviceId); }} className="mt-3 rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white">Tentar novamente</button>
          </> : <LoadingRows label="Carregando preços por raça..." />}
        </div>
      ) : filtered.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Nenhuma raça encontrada.</p> : <>
        <div className={`hidden px-1 pb-2 text-[10px] font-bold uppercase tracking-[.12em] text-slate-400 lg:grid ${rowGrid}`}>
          <span>Raça</span><span>Porte</span><span>Pelagem</span><span>Observações</span><span>Preço (R$)</span><span className="text-right">Salvar</span>
        </div>
        <ul>
          {filtered.map((breed) => <BreedRow key={`${breed.id}:${serviceId}`} breed={breed} service={selectedService} serviceId={serviceId} existingRule={rulesByBreed.get(breed.id)} canManage={canManage} onSaved={handleSaved} />)}
        </ul>
      </>}
    </Panel>
  </>;
}
