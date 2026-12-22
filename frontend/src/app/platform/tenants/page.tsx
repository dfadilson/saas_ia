"use client";

import Link from "next/link";
import { Fragment, useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError, api, type PlatformTenant } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";

export default function PlatformTenantsPage() {
  const [tenants, setTenants] = useState<PlatformTenant[]>([]);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [ownerUsername, setOwnerUsername] = useState("");
  const [ownerPassword, setOwnerPassword] = useState("");
  const [vertical, setVertical] = useState<"PETSHOP" | "BARBEARIA">("PETSHOP");
  const [modules, setModules] = useState({ pets: true, pickup_delivery: true, instagram: false, services: false });
  const [isOwner, setIsOwner] = useState(false);
  const [aal2, setAal2] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      const profile = await api.me();
      setIsOwner(profile.platform_roles.includes("PLATFORM_OWNER"));
      const assurance = await createClient().auth.mfa.getAuthenticatorAssuranceLevel();
      setAal2(assurance.data?.currentLevel === "aal2");
      if (!profile.platform_roles.includes("PLATFORM_OWNER")) return;
      setTenants(await api.platformTenants());
    } catch (cause) {
      setError(cause instanceof ApiError && cause.status === 403 ? "A área exige o papel PLATFORM_OWNER e MFA AAL2." : cause instanceof Error ? cause.message : "Não foi possível carregar a administração.");
    } finally { setLoading(false); }
  }, []);
  // Resolve platform claims after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  function updateName(value: string) {
    setName(value);
    if (!slug || slug === slugify(name)) setSlug(slugify(value));
  }

  function selectVertical(value: "PETSHOP" | "BARBEARIA") {
    setVertical(value);
    setModules((current) => value === "PETSHOP" ? { ...current, pets: true, pickup_delivery: true, services: false } : { ...current, pets: false, pickup_delivery: false, services: true });
  }

  async function createTenant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      await api.createPlatformTenant({ name: name.trim(), slug, owner_username: ownerUsername.trim(), owner_password: ownerPassword, vertical_type: vertical, enabled_modules: modules });
      setMessage(`Estabelecimento criado. Login inicial: ${ownerUsername}@iadeveloper.cloud. Entregue a senha por canal seguro.`);
      setName(""); setSlug(""); setOwnerUsername(""); setOwnerPassword("");
      await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível criar o estabelecimento."); }
    finally { setBusy(false); }
  }

  const [action, setAction] = useState<{ id: string; kind: "deactivate" | "delete" } | null>(null);
  const [confirmSlug, setConfirmSlug] = useState("");
  const [rowBusy, setRowBusy] = useState("");

  function openAction(id: string, kind: "deactivate" | "delete") { setAction({ id, kind }); setConfirmSlug(""); setError(""); setMessage(""); }

  async function changeStatus(tenant: PlatformTenant, active: boolean) {
    setRowBusy(tenant.id); setError(""); setMessage("");
    try {
      await api.setPlatformTenantActive(tenant.id, active);
      setAction(null);
      setMessage(active ? `${tenant.name} foi reativado.` : `${tenant.name} foi desativado. Os dados continuam salvos e podem ser reativados quando quiser.`);
      await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível alterar o estado do estabelecimento."); }
    finally { setRowBusy(""); }
  }

  async function removeTenant(tenant: PlatformTenant) {
    setRowBusy(tenant.id); setError(""); setMessage("");
    try {
      await api.deletePlatformTenant(tenant.id, confirmSlug.trim());
      setAction(null); setConfirmSlug("");
      setMessage(`${tenant.name} foi excluído definitivamente.`);
      await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível excluir o estabelecimento."); }
    finally { setRowBusy(""); }
  }

  const blocked = !isOwner || !aal2;
  return <main className="min-h-screen bg-[#f6f8fc] px-4 py-8 text-slate-900 sm:px-8">
    <div className="mx-auto max-w-6xl">
      <header className="mb-8 flex items-center justify-between"><Link href="/platform/tenants" className="text-lg font-bold">Zuxo<span className="text-blue-700">IA</span></Link><span className="rounded-full bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-800">Administração da plataforma</span></header>
      <div className="mb-8"><p className="text-[10px] font-bold uppercase tracking-[.17em] text-blue-700">Acesso global restrito</p><h1 className="mt-2 text-3xl font-semibold tracking-tight">Estabelecimentos</h1><p className="mt-2 text-sm text-slate-500">Crie tenants e defina vertical, módulos e administrador inicial.</p></div>
      {error && <div role="alert" className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}
      {message && <div role="status" className="mb-5 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-800">{message}</div>}
      {!loading && !isOwner && <div role="alert" className="mb-5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">Esta conta não possui o papel global PLATFORM_OWNER.</div>}
      {!loading && isOwner && !aal2 && <div role="alert" className="mb-5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">Confirme o MFA TOTP (AAL2) e atualize a página para administrar tenants.</div>}
      {isOwner && <><section className="mb-8 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <h2 className="text-base font-semibold">Novo estabelecimento</h2>
        <form onSubmit={createTenant} className="mt-5 grid gap-4 md:grid-cols-2">
          <label className="text-xs font-semibold">Nome<input required minLength={2} maxLength={160} value={name} onChange={(event) => updateName(event.target.value)} className={fieldClass} /></label>
          <label className="text-xs font-semibold">Slug<input required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" maxLength={80} value={slug} onChange={(event) => setSlug(event.target.value)} className={fieldClass} /></label>
          <label className="text-xs font-semibold">Usuário do administrador<input required pattern="[a-z0-9._-]{3,40}" value={ownerUsername} onChange={(event) => setOwnerUsername(event.target.value.toLowerCase())} className={fieldClass} /><span className="mt-1 block text-xs text-slate-500">@iadeveloper.cloud</span></label>
          <label className="text-xs font-semibold">Senha inicial<input required type="text" minLength={12} maxLength={72} value={ownerPassword} onChange={(event) => setOwnerPassword(event.target.value)} className={fieldClass} /><button type="button" onClick={() => setOwnerPassword(makePassword())} className="mt-2 rounded-lg border px-3 py-2 text-xs">Gerar senha</button><button type="button" disabled={!ownerPassword} onClick={() => void navigator.clipboard?.writeText(ownerPassword)} className="ml-2 rounded-lg border px-3 py-2 text-xs">Copiar</button></label>
          <label className="text-xs font-semibold">Vertical<select value={vertical} onChange={(event) => selectVertical(event.target.value as "PETSHOP" | "BARBEARIA")} className={fieldClass}><option value="PETSHOP">Pet Shop</option><option value="BARBEARIA">Barbearia</option></select></label>
          <fieldset className="md:col-span-2"><legend className="mb-2 text-xs font-semibold">Módulos opcionais</legend><div className="flex flex-wrap gap-3">{(["pets", "pickup_delivery", "services", "instagram"] as const).map((module) => <label key={module} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs"><input type="checkbox" disabled={vertical === "BARBEARIA" && (module === "pets" || module === "pickup_delivery")} checked={modules[module]} onChange={(event) => setModules((current) => ({ ...current, [module]: event.target.checked }))} />{module === "pets" ? "Pets e raças" : module === "pickup_delivery" ? "Leva e traz" : module === "services" ? "Serviços (catálogo)" : "Instagram (em breve)"}</label>)}</div></fieldset>
          <div className="md:col-span-2"><button disabled={busy || blocked} className="rounded-xl bg-blue-700 px-5 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Criando…" : "Criar tenant e administrador"}</button></div>
        </form>
      </section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"><div className="mb-5 flex items-center justify-between"><div><h2 className="text-base font-semibold">Tenants cadastrados</h2><p className="mt-1 text-xs text-slate-500">{tenants.length} estabelecimento(s). Para excluir, desative primeiro.</p></div></div>{loading ? <p className="py-8 text-center text-sm text-slate-500">Carregando…</p> : tenants.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Nenhum tenant disponível.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left"><thead><tr className="border-b border-slate-100 text-[10px] uppercase tracking-wider text-slate-400"><th className="pb-3">Estabelecimento</th><th className="pb-3">Vertical</th><th className="pb-3">Módulos</th><th className="pb-3">Estado</th><th className="pb-3 text-right">Ações</th></tr></thead><tbody>{tenants.map((tenant) => <Fragment key={tenant.id}><tr className="border-b border-slate-50 last:border-0"><td className="py-4"><p className="text-sm font-semibold">{tenant.name}</p><p className="font-mono text-[10px] text-slate-400">{tenant.slug}</p></td><td className="py-4 text-sm">{tenant.vertical_type === "PETSHOP" ? "Pet Shop" : "Barbearia"}</td><td className="py-4 text-xs text-slate-600">{Object.entries(tenant.enabled_modules).filter(([, enabled]) => enabled).map(([module]) => module.replaceAll("_", " ")).join(", ") || "Core"}</td><td className="py-4 text-xs">{tenant.is_active ? "Ativo" : <span className="font-semibold text-amber-800">Inativo</span>}</td><td className="py-4 text-right"><div className="flex flex-wrap justify-end gap-3">{tenant.is_active ? <button disabled={blocked || rowBusy === tenant.id} onClick={() => openAction(tenant.id, "deactivate")} className="text-xs font-semibold text-amber-800 disabled:opacity-50">Desativar</button> : <><button disabled={blocked || rowBusy === tenant.id} onClick={() => void changeStatus(tenant, true)} className="text-xs font-semibold text-blue-700 disabled:opacity-50">Reativar</button><button disabled={blocked || rowBusy === tenant.id} onClick={() => openAction(tenant.id, "delete")} className="text-xs font-semibold text-rose-700 disabled:opacity-50">Excluir</button></>}</div></td></tr>{action?.id === tenant.id && <tr className="border-b border-slate-50"><td colSpan={5} className="pb-4">{action.kind === "deactivate" ? <div className="rounded-xl border border-amber-200 bg-amber-50 p-4"><p className="text-sm font-semibold text-amber-900">Desativar {tenant.name}?</p><p className="mt-1 text-xs leading-5 text-amber-900">Os funcionários deixam de acessar o portal e a IA para de responder no WhatsApp. Nada é apagado e você pode reativar quando quiser.</p><div className="mt-3 flex flex-wrap gap-2"><button disabled={rowBusy === tenant.id} onClick={() => void changeStatus(tenant, false)} className="rounded-lg bg-amber-700 px-3 py-2.5 text-xs font-semibold text-white disabled:opacity-60">{rowBusy === tenant.id ? "Desativando…" : "Desativar"}</button><button onClick={() => setAction(null)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700">Cancelar</button></div></div> : <div className="rounded-xl border border-rose-200 bg-rose-50 p-4"><p className="text-sm font-semibold text-rose-800">Excluir {tenant.name} definitivamente?</p><p className="mt-1 text-xs leading-5 text-rose-700">Remove clientes, pets, agenda, conversas, funcionários e as contas de login exclusivas deste estabelecimento, e desconecta o WhatsApp. O histórico de auditoria é mantido. Esta ação não pode ser desfeita.</p><label className="mt-3 block text-xs font-semibold text-rose-800">Digite <span className="font-mono">{tenant.slug}</span> para confirmar<input value={confirmSlug} onChange={(event) => setConfirmSlug(event.target.value)} autoComplete="off" className="mt-1.5 w-full max-w-sm rounded-xl border border-rose-200 bg-white px-3.5 py-3 text-sm font-normal text-slate-900 outline-none focus:border-rose-700" /></label><div className="mt-3 flex flex-wrap gap-2"><button disabled={rowBusy === tenant.id || confirmSlug.trim() !== tenant.slug} onClick={() => void removeTenant(tenant)} className="rounded-lg bg-rose-700 px-3 py-2.5 text-xs font-semibold text-white disabled:opacity-50">{rowBusy === tenant.id ? "Excluindo…" : "Excluir definitivamente"}</button><button onClick={() => setAction(null)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700">Cancelar</button></div></div>}</td></tr>}</Fragment>)}</tbody></table></div>}</section>
    </>}</div>
  </main>;
}

function slugify(value: string) { return value.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 80); }
const fieldClass = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 focus:ring-4 focus:ring-blue-700/10";
function makePassword() { const groups = ["ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnopqrstuvwxyz", "23456789", "!@#$%&*"]; const all = groups.join(""); const bytes = crypto.getRandomValues(new Uint8Array(20)); const values = groups.map((group, index) => group[bytes[index] % group.length]); for (let i = 4; i < 20; i++) values.push(all[bytes[i] % all.length]); for (let i = values.length - 1; i > 0; i--) { const j = bytes[20 - values.length + i] % (i + 1); [values[i], values[j]] = [values[j], values[i]]; } return values.join(""); }
