"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type BreedServiceRule, type Service, type TenantBreed } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const sizes = ["SMALL", "MEDIUM", "LARGE", "GIANT"] as const;
const coats = ["SHORT", "MEDIUM", "LONG", "DOUBLE_COAT"] as const;
const labels: Record<string, string> = { SMALL: "Pequeno", MEDIUM: "Médio", LARGE: "Grande", GIANT: "Gigante", SHORT: "Curta", LONG: "Longa", DOUBLE_COAT: "Dupla" };
const field = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none focus:border-blue-700";

export default function BreedsPage() {
  const { tenant } = usePortal();
  const [breeds, setBreeds] = useState<TenantBreed[]>([]); const [services, setServices] = useState<Service[]>([]);
  const [search, setSearch] = useState(""); const [loading, setLoading] = useState(true); const [error, setError] = useState("");
  const [newName, setNewName] = useState(""); const [newSize, setNewSize] = useState("SMALL"); const [newCoat, setNewCoat] = useState("SHORT"); const [newSpecies, setNewSpecies] = useState("DOG");
  const [ruleBreed, setRuleBreed] = useState(""); const [ruleService, setRuleService] = useState(""); const [ruleMinutes, setRuleMinutes] = useState(""); const [rulePrice, setRulePrice] = useState(""); const [ruleNotes, setRuleNotes] = useState("");
  const [rules, setRules] = useState<BreedServiceRule[]>([]);
  const [busy, setBusy] = useState(false);
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const load = useCallback(async () => {
    if (!tenant || tenant.vertical_type !== "PETSHOP" || tenant.enabled_modules.pets !== true) return;
    try { const [breedRows, serviceRows] = await Promise.all([api.breeds(tenant.tenant_id), api.services(tenant.tenant_id)]); setBreeds(breedRows); setServices(serviceRows); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar o guia de raças."); }
    finally { setLoading(false); }
  }, [tenant]);
  // Fetching is an external sync; state changes after the request settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (tenant && ruleBreed) void api.breedRules(tenant.tenant_id, ruleBreed).then(setRules).catch((cause: unknown) => setError(cause instanceof Error ? cause.message : "Não foi possível carregar as particularidades.")); }, [tenant, ruleBreed]);

  async function editBreed(breedId: string, patch: Record<string, unknown>) {
    if (!tenant) return;
    try { await api.updateBreed(tenant.tenant_id, breedId, patch); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível atualizar a raça."); }
  }
  async function addBreed(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!tenant) return; setBusy(true); setError("");
    try { await api.createBreed(tenant.tenant_id, { name: newName.trim(), default_size: newSize, coat_type: newCoat, species: newSpecies }); setNewName(""); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar a raça."); }
    finally { setBusy(false); }
  }
  async function saveRule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!tenant || !ruleBreed || !ruleService) return; setBusy(true); setError("");
    try { await api.upsertBreedRule(tenant.tenant_id, ruleBreed, { service_id: ruleService, custom_duration_minutes: ruleMinutes ? Number(ruleMinutes) : null, custom_price: rulePrice ? rulePrice.replace(",", ".") : null, notes_for_ai: ruleNotes.trim() || null }); setRuleMinutes(""); setRulePrice(""); setRuleNotes(""); setRules(await api.breedRules(tenant.tenant_id, ruleBreed)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível salvar a particularidade."); }
    finally { setBusy(false); }
  }

  const filtered = breeds.filter((breed) => breed.name.toLocaleLowerCase("pt-BR").includes(search.toLocaleLowerCase("pt-BR")));
  if (!tenant || tenant.vertical_type !== "PETSHOP" || tenant.enabled_modules.pets !== true) return <><PageTitle eyebrow="Cadastro de pets" title="Guia de raças" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">O Guia de raças requer a vertical Pet Shop e o módulo de pets ativo.</p></Panel></>;
  return <>
    <PageTitle eyebrow="Cadastro de pets" title="Guia de raças" description="Revise os portes sugeridos e registre particularidades que afetam o atendimento." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Raças deste estabelecimento" subtitle="Os dados iniciais são sugestões editáveis.">
      <div className="mb-4 flex flex-col gap-3 sm:flex-row"><input aria-label="Buscar raça" className={`${field} min-w-0 flex-1`} placeholder="Buscar raça..." value={search} onChange={(event) => setSearch(event.target.value)} />
        {canManage && <form onSubmit={addBreed} className="flex flex-wrap gap-2"><input required aria-label="Nome da nova raça" className={field} placeholder="Nova raça" value={newName} onChange={(event) => setNewName(event.target.value)} /><select aria-label="Espécie" className={field} value={newSpecies} onChange={(event) => setNewSpecies(event.target.value)}><option value="DOG">Cão</option><option value="CAT">Gato</option><option value="OTHER">Outro</option></select><select aria-label="Porte padrão" className={field} value={newSize} onChange={(event) => setNewSize(event.target.value)}>{sizes.map((size) => <option key={size} value={size}>{labels[size]}</option>)}</select><select aria-label="Pelagem" className={field} value={newCoat} onChange={(event) => setNewCoat(event.target.value)}>{coats.map((coat) => <option key={coat} value={coat}>{labels[coat] ?? coat}</option>)}</select><button disabled={busy} className="rounded-lg bg-blue-800 px-3 py-2 text-xs font-semibold text-white">＋ Raça</button></form>}
      </div>
      {loading ? <LoadingRows /> : filtered.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Nenhuma raça encontrada.</p> : <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{filtered.map((breed) => <article key={breed.id} className={`rounded-xl border p-4 ${breed.is_active ? "border-slate-100" : "border-slate-100 bg-slate-50 opacity-70"}`}><div className="flex items-start justify-between gap-2"><div><h2 className="text-sm font-semibold">{breed.name}</h2><p className="mt-1 text-[11px] text-slate-500">{breed.species === "CAT" ? "Gato" : breed.species === "DOG" ? "Cão" : "Outro"} · {breed.is_active ? "Ativa" : "Inativa"}</p></div>{canManage && <button onClick={() => void editBreed(breed.id, { is_active: !breed.is_active })} className="text-[11px] font-semibold text-blue-800">{breed.is_active ? "Desativar" : "Ativar"}</button>}</div><div className="mt-3 grid grid-cols-2 gap-2"><label className="text-[10px] font-semibold text-slate-500">Porte<select disabled={!canManage} className={`${field} mt-1 w-full`} value={breed.default_size} onChange={(event) => void editBreed(breed.id, { default_size: event.target.value })}>{sizes.map((size) => <option key={size} value={size}>{labels[size]}</option>)}</select></label><label className="text-[10px] font-semibold text-slate-500">Pelagem<select disabled={!canManage} className={`${field} mt-1 w-full`} value={breed.coat_type} onChange={(event) => void editBreed(breed.id, { coat_type: event.target.value })}>{coats.map((coat) => <option key={coat} value={coat}>{labels[coat] ?? coat}</option>)}</select></label></div><label className="mt-2 block text-[10px] font-semibold text-slate-500">Notas<textarea disabled={!canManage} maxLength={2000} defaultValue={breed.notes ?? ""} onBlur={(event) => { const value = event.currentTarget.value.trim() || null; if (value !== breed.notes) void editBreed(breed.id, { notes: value }); }} className={`${field} mt-1 min-h-14 w-full resize-y text-xs font-normal`} placeholder="Observações do estabelecimento" /></label></article>)}</div>}
    </Panel>
    {canManage && <Panel title="Particularidade por serviço" subtitle="Informe somente os ajustes específicos. O catálogo por porte cobre os demais valores."><form onSubmit={saveRule} className="grid gap-3 md:grid-cols-2 xl:grid-cols-5"><label className="text-xs font-semibold">Raça<select required className={`${field} mt-1.5 w-full`} value={ruleBreed} onChange={(event) => setRuleBreed(event.target.value)}><option value="">Selecione</option>{breeds.filter((breed) => breed.is_active).map((breed) => <option key={breed.id} value={breed.id}>{breed.name}</option>)}</select></label><label className="text-xs font-semibold">Serviço<select required className={`${field} mt-1.5 w-full`} value={ruleService} onChange={(event) => setRuleService(event.target.value)}><option value="">Selecione</option>{services.filter((service) => service.is_active).map((service) => <option key={service.id} value={service.id}>{service.name}</option>)}</select></label><label className="text-xs font-semibold">Duração específica<input type="number" min={1} max={1440} placeholder="min" className={`${field} mt-1.5 w-full`} value={ruleMinutes} onChange={(event) => setRuleMinutes(event.target.value)} /></label><label className="text-xs font-semibold">Preço específico<input type="number" min="0" step="0.01" placeholder="R$" className={`${field} mt-1.5 w-full`} value={rulePrice} onChange={(event) => setRulePrice(event.target.value)} /></label><label className="text-xs font-semibold">Observação para IA<input maxLength={2000} className={`${field} mt-1.5 w-full`} placeholder="Ex.: secagem demorada" value={ruleNotes} onChange={(event) => setRuleNotes(event.target.value)} /></label><div className="md:col-span-2 xl:col-span-5"><button disabled={busy} className="rounded-xl bg-blue-800 px-4 py-2.5 text-xs font-semibold text-white">Salvar particularidade</button></div></form>{ruleBreed && rules.length > 0 && <div className="mt-4 space-y-2">{rules.map((rule) => <p key={rule.id} className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">{services.find((service) => service.id === rule.service_id)?.name ?? "Serviço"}: {rule.custom_duration_minutes ? `${rule.custom_duration_minutes} min` : "duração por porte"}{rule.custom_price !== null ? ` · R$ ${rule.custom_price}` : " · preço por porte"}{rule.notes_for_ai ? ` · ${rule.notes_for_ai}` : ""}</p>)}</div>}</Panel>}
  </>;
}
