"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type TenantMember } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const roles: TenantMember["role"][] = ["MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"];
const roleName: Record<TenantMember["role"], string> = { TENANT_ADMIN: "Administrador do estabelecimento", MANAGER: "Gerente", RECEPTIONIST: "Atendimento", PROFESSIONAL: "Profissional", DRIVER: "Motorista" };
const makePassword = () => { const groups = ["ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnopqrstuvwxyz", "23456789", "!@#$%&*"]; const all = groups.join(""); const bytes = crypto.getRandomValues(new Uint8Array(20)); const values = groups.map((group, index) => group[bytes[index] % group.length]); for (let i = 4; i < 20; i++) values.push(all[bytes[i] % all.length]); for (let i = values.length - 1; i > 0; i--) { const j = bytes[20 - values.length + i] % (i + 1); [values[i], values[j]] = [values[j], values[i]]; } return values.join(""); };

export default function TeamPage() {
  const { me, tenant } = usePortal();
  const [members, setMembers] = useState<TenantMember[]>([]);
  const [username, setUsername] = useState(""); const [displayName, setDisplayName] = useState(""); const [password, setPassword] = useState("");
  const [role, setRole] = useState<TenantMember["role"]>("RECEPTIONIST");
  const [resetUser, setResetUser] = useState(""); const [resetPassword, setResetPassword] = useState(""); const [deleteUser, setDeleteUser] = useState("");
  const [busy, setBusy] = useState(false); const [busyId, setBusyId] = useState(""); const [loading, setLoading] = useState(true); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const canManage = tenant?.role === "TENANT_ADMIN" || tenant?.role === "MANAGER";
  const isOwner = me?.platform_roles?.includes("PLATFORM_OWNER") === true;
  const canManageAdmins = tenant?.role === "TENANT_ADMIN" || isOwner;
  // Activate/deactivate/delete: never on yourself; administrators only by another administrator or a platform owner.
  const canActOn = (member: TenantMember) => canManage && member.user_id !== me?.user_id && (member.role !== "TENANT_ADMIN" || canManageAdmins);
  const canResetFor = (member: TenantMember) => canManage && (member.role !== "TENANT_ADMIN" || isOwner);
  const load = useCallback(async () => { if (!tenant) return; try { setMembers(await api.members(tenant.tenant_id)); setError(""); } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar a equipe."); } finally { setLoading(false); } }, [tenant]);
  // Load data after mounting the authenticated portal.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!tenant) return; setBusy(true); setError(""); setMessage("");
    try { await api.createMember(tenant.tenant_id, { username, password, display_name: displayName, role }); setMessage(`Conta criada: ${username}@iadeveloper.cloud. Entregue a senha ao funcionário por canal seguro.`); setUsername(""); setPassword(""); setDisplayName(""); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível criar o usuário."); } finally { setBusy(false); }
  }
  async function update(member: TenantMember, patch: Partial<Pick<TenantMember, "role" | "is_active">>) { if (!tenant) return; setBusyId(member.user_id); setError(""); try { await api.updateMember(tenant.tenant_id, member.user_id, patch); await load(); } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível atualizar o vínculo."); } finally { setBusyId(""); } }
  async function reset(member: TenantMember) { if (!tenant || !resetPassword) return; setBusyId(member.user_id); setError(""); setMessage(""); try { await api.resetMemberPassword(tenant.tenant_id, member.user_id, resetPassword); setMessage(`Senha atualizada para ${member.email ?? "o usuário selecionado"}.`); setResetUser(""); setResetPassword(""); } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível redefinir a senha."); } finally { setBusyId(""); } }
  async function remove(member: TenantMember) { if (!tenant) return; setBusyId(member.user_id); setError(""); setMessage(""); try { await api.deleteMember(tenant.tenant_id, member.user_id); setMessage(`${member.email ?? "O funcionário"} foi excluído da equipe.`); setDeleteUser(""); await load(); } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível excluir o funcionário."); } finally { setBusyId(""); } }
  const allowedRoles = roles.filter((item) => item !== "DRIVER" || tenant?.enabled_modules.pickup_delivery === true);
  const copy = async (value: string) => navigator.clipboard?.writeText(value);

  return <>
    <PageTitle eyebrow="Acessos do estabelecimento" title="Equipe" description="Contas locais protegidas por vínculo ao estabelecimento." />
    {error && <div className="mb-5"><InlineError message={error} /></div>}{message && <p role="status" className="mb-5 rounded-xl bg-blue-50 p-3 text-sm text-blue-900">{message}</p>}
    {!canManage && <Panel title="Acesso restrito"><p className="text-sm text-slate-600">Somente gerentes e administradores do estabelecimento podem gerenciar a equipe.</p></Panel>}
    {canManage && <Panel title="Criar funcionário" subtitle="O identificador usa o domínio corporativo fixo @iadeveloper.cloud.">
      <form onSubmit={create} className="grid gap-3 md:grid-cols-2">
        <label className="text-xs font-semibold">Nome<input required maxLength={160} value={displayName} onChange={(e) => setDisplayName(e.target.value)} className={inputClass} /></label>
        <label className="text-xs font-semibold">Usuário<input required pattern="[a-z0-9._-]{3,40}" value={username} onChange={(e) => setUsername(e.target.value.toLowerCase())} className={inputClass} /><span className="mt-1 block text-xs text-slate-500">@iadeveloper.cloud</span></label>
        <label className="text-xs font-semibold">Senha inicial<input required minLength={8} maxLength={72} type="text" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputClass} /></label>
        <label className="text-xs font-semibold">Papel<select value={role} onChange={(e) => setRole(e.target.value as TenantMember["role"])} className={inputClass}>{allowedRoles.map((item) => <option key={item} value={item}>{roleName[item]}</option>)}</select></label>
        <div className="flex flex-wrap gap-2 md:col-span-2"><button type="button" onClick={() => setPassword(makePassword())} className={secondary}>Gerar senha</button><button type="button" disabled={!password} onClick={() => void copy(password)} className={secondary}>Copiar</button><button disabled={busy} className={primary}>{busy ? "Criando…" : "Criar conta"}</button></div>
      </form>
    </Panel>}
    <Panel title="Usuários vinculados" subtitle={`${members.length} membro(s) visíveis neste estabelecimento`}>
      {loading ? <LoadingRows /> : members.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Ainda não há funcionários vinculados.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left"><thead><tr className="border-b text-[10px] uppercase tracking-wider text-slate-400"><th className="pb-3">Funcionário</th><th className="pb-3">Papel</th><th className="pb-3">Estado</th><th /></tr></thead><tbody>{members.map((member) => <tr key={member.user_id} className="border-b border-slate-50"><td className="py-4 text-sm">{member.email ?? "Usuário da equipe"}</td><td className="py-4">{canManage && member.role !== "TENANT_ADMIN" ? <select disabled={busyId === member.user_id} value={member.role} onChange={(e) => void update(member, { role: e.target.value as TenantMember["role"] })} className="rounded-lg border px-3 py-2 text-xs">{allowedRoles.map((item) => <option key={item} value={item}>{roleName[item]}</option>)}</select> : roleName[member.role]}</td><td className="py-4 text-xs">{member.is_active ? "Ativo" : "Inativo"}</td><td className="py-4 text-right">{canManage && <div className="flex justify-end gap-3">{canActOn(member) && <button onClick={() => void update(member, { is_active: !member.is_active })} className="text-xs font-semibold text-blue-700">{member.is_active ? "Desativar" : "Reativar"}</button>}{canResetFor(member) && <button onClick={() => { setResetUser(resetUser === member.user_id ? "" : member.user_id); setResetPassword(""); setDeleteUser(""); }} className="text-xs font-semibold text-slate-700">Resetar senha</button>}{canActOn(member) && <button onClick={() => { setDeleteUser(deleteUser === member.user_id ? "" : member.user_id); setResetUser(""); setResetPassword(""); }} className="text-xs font-semibold text-rose-700">Excluir</button>}</div>}{deleteUser === member.user_id && canManage && <div className="mt-3 flex flex-col items-end gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-right"><p className="max-w-sm text-xs leading-5 text-rose-900">Excluir {member.email ?? "este funcionário"}? O acesso será removido imediatamente e a ação não pode ser desfeita.</p><div className="flex gap-2"><button onClick={() => setDeleteUser("")} className={secondary}>Cancelar</button><button disabled={busyId === member.user_id} onClick={() => void remove(member)} className="rounded-xl bg-rose-700 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">{busyId === member.user_id ? "Excluindo…" : "Excluir definitivamente"}</button></div></div>}{resetUser === member.user_id && canManage && <div className="mt-3 flex justify-end gap-2"><input aria-label="Nova senha" type="text" minLength={8} maxLength={72} value={resetPassword} onChange={(e) => setResetPassword(e.target.value)} className="w-48 rounded-lg border px-2 py-2 text-xs"/><button onClick={() => setResetPassword(makePassword())} className={secondary}>Gerar</button><button onClick={() => void copy(resetPassword)} className={secondary}>Copiar</button><button disabled={busyId === member.user_id || resetPassword.length < 8} onClick={() => void reset(member)} className={primary}>Salvar</button></div>}</td></tr>)}</tbody></table></div>}
    </Panel>
  </>;
}
const inputClass = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm";
const primary = "rounded-xl bg-blue-700 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50";
const secondary = "rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50";
