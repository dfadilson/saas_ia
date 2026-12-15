"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type TenantMember } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const roles: TenantMember["role"][] = ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"];
const roleName: Record<TenantMember["role"], string> = { TENANT_ADMIN: "Administrador do estabelecimento", MANAGER: "Gerente", RECEPTIONIST: "Atendimento", PROFESSIONAL: "Profissional", DRIVER: "Motorista" };

export default function TeamPage() {
  const { tenant } = usePortal();
  const [members, setMembers] = useState<TenantMember[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<TenantMember["role"]>("RECEPTIONIST");
  const [busy, setBusy] = useState(false);
  const [busyId, setBusyId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const canManage = tenant?.role === "TENANT_ADMIN";
  const load = useCallback(async () => {
    if (!tenant) return;
    try { setMembers(await api.members(tenant.tenant_id)); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar a equipe."); }
    finally { setLoading(false); }
  }, [tenant]);
  // Resolve staff data after the page mounts.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant) return;
    setBusy(true); setError("");
    try { await api.inviteMember(tenant.tenant_id, email.trim(), role); setEmail(""); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível enviar o convite."); }
    finally { setBusy(false); }
  }

  async function update(member: TenantMember, patch: Partial<Pick<TenantMember, "role" | "is_active">>) {
    if (!tenant) return;
    setBusyId(member.user_id); setError("");
    try { await api.updateMember(tenant.tenant_id, member.user_id, patch); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível atualizar o vínculo."); }
    finally { setBusyId(""); }
  }

  const allowedRoles = roles.filter((item) => item !== "DRIVER" || tenant?.enabled_modules.pickup_delivery === true);

  return <>
    <PageTitle eyebrow="Acessos do estabelecimento" title="Equipe" description="Convide funcionários e gerencie somente papéis locais deste estabelecimento." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    {canManage && <Panel title="Convidar funcionário" subtitle="O convite cria um usuário do Supabase e um vínculo restrito a este estabelecimento.">
      <form onSubmit={invite} className="grid gap-3 sm:grid-cols-[1fr_280px_auto]">
        <label className="text-xs font-semibold text-slate-700">E-mail<input required type="email" maxLength={254} className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label className="text-xs font-semibold text-slate-700">Papel<select className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm" value={role} onChange={(event) => setRole(event.target.value as TenantMember["role"])}>{allowedRoles.map((item) => <option key={item} value={item}>{roleName[item]}</option>)}</select></label>
        <button disabled={busy} className="self-end rounded-xl bg-blue-700 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Enviando…" : "Enviar convite"}</button>
      </form>
    </Panel>}
    <Panel title="Usuários vinculados" subtitle={`${members.length} membro(s) · papéis limitados a ${tenant?.tenant_name ?? "este estabelecimento"}`}>
      {loading ? <LoadingRows /> : members.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Ainda não há funcionários vinculados.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[700px] text-left"><thead><tr className="border-b border-slate-100 text-[10px] uppercase tracking-wider text-slate-400"><th className="pb-3 font-semibold">Funcionário</th><th className="pb-3 font-semibold">Papel local</th><th className="pb-3 font-semibold">Estado</th><th /></tr></thead><tbody>{members.map((member) => <tr key={member.user_id} className="border-b border-slate-50 last:border-0"><td className="py-4"><p className="text-sm font-semibold text-slate-800">{member.email ?? "Usuário Supabase"}</p><p className="mt-1 font-mono text-[10px] text-slate-400">{member.user_id}</p>{member.professional && <p className="mt-1 text-xs text-slate-500">Agenda: {member.professional.display_name}</p>}</td><td className="py-4">{canManage ? <select disabled={busyId === member.user_id} aria-label={`Papel de ${member.email ?? member.user_id}`} value={member.role} onChange={(event) => void update(member, { role: event.target.value as TenantMember["role"] })} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">{allowedRoles.map((item) => <option key={item} value={item}>{roleName[item]}</option>)}</select> : <span className="text-sm">{roleName[member.role]}</span>}</td><td className="py-4"><span className={`rounded-full px-2.5 py-1 text-[10px] font-semibold ${member.is_active ? "bg-blue-50 text-blue-800" : "bg-slate-100 text-slate-600"}`}>{member.is_active ? "Ativo" : "Inativo"}</span></td><td className="py-4 text-right">{canManage && <button disabled={busyId === member.user_id} onClick={() => void update(member, { is_active: !member.is_active })} className="text-xs font-semibold text-blue-700">{member.is_active ? "Desativar" : "Reativar"}</button>}</td></tr>)}</tbody></table></div>}
    </Panel>
  </>;
}
