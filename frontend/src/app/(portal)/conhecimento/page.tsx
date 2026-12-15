"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type KnowledgeEntry } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, Panel, StatusPill } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

export default function KnowledgePage() {
  const { tenant } = usePortal();
  const [entries, setEntries] = useState<KnowledgeEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [busyId, setBusyId] = useState("");
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;

  const load = useCallback(async () => {
    if (!tenant) return;
    try { setEntries(await api.knowledge(tenant.tenant_id)); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar a base de conhecimento."); }
    finally { setLoading(false); }
  }, [tenant]);
  // Fetching is an external sync; load updates state only after the API promise settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function approve(entryId: string) {
    if (!tenant) return;
    setBusyId(entryId); setError("");
    try { await api.approveKnowledge(tenant.tenant_id, entryId); await load(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível aprovar esta regra."); }
    finally { setBusyId(""); }
  }

  return <>
    <PageTitle eyebrow="Conteúdo do atendimento" title="Base de conhecimento" description="Registre respostas e regras específicas do estabelecimento. A IA consulta apenas itens aprovados." action={canManage ? <button onClick={() => setOpen(true)} className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-900">＋ Nova regra</button> : undefined} />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Regras do estabelecimento" subtitle={`${entries.length} item(ns) cadastrado(s)`}>
      {loading ? <LoadingRows /> : entries.length === 0 ? <div className="rounded-xl bg-slate-50 px-5 py-12 text-center"><span className="text-3xl text-blue-700">◇</span><p className="mt-3 text-sm font-semibold">Sua base ainda está vazia</p><p className="mt-1 text-xs text-slate-500">Cadastre informações confiáveis sobre o atendimento.</p></div> : <div className="space-y-3">{entries.map((entry) => <article key={entry.id} className="rounded-xl border border-slate-100 p-4 sm:p-5"><div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start"><div className="min-w-0"><div className="flex flex-wrap items-center gap-2"><span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-600">{entry.category}</span><StatusPill value={entry.status} /></div><h3 className="mt-3 text-sm font-semibold text-slate-900">{entry.question_or_topic}</h3><p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-slate-600">{entry.answer_or_rule}</p><p className="mt-3 text-[10px] text-slate-400">Criado em {formatDateTime(entry.created_at, tenant?.timezone)}{entry.approved_at ? ` · aprovado em ${formatDateTime(entry.approved_at, tenant?.timezone)}` : ""}</p></div>{canManage && entry.status === "DRAFT" && <button disabled={busyId === entry.id} onClick={() => void approve(entry.id)} className="shrink-0 rounded-lg border border-blue-200 px-3 py-2 text-xs font-semibold text-blue-800 hover:bg-blue-50 disabled:opacity-50">{busyId === entry.id ? "Aprovando..." : "Aprovar regra"}</button>}</div></article>)}</div>}
    </Panel>
    {open && tenant && <KnowledgeDialog tenantId={tenant.tenant_id} onClose={() => setOpen(false)} onCreated={() => { setOpen(false); void load(); }} />}
  </>;
}

function KnowledgeDialog({ tenantId, onClose, onCreated }: { tenantId: string; onClose: () => void; onCreated: () => void }) {
  const [category, setCategory] = useState("");
  const [topic, setTopic] = useState("");
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputClass = "mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-3 text-sm outline-none focus:border-blue-700 focus:ring-4 focus:ring-blue-700/10";
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try { await api.createKnowledge(tenantId, { category, question_or_topic: topic, answer_or_rule: answer }); onCreated(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível salvar a regra."); }
    finally { setBusy(false); }
  }
  return <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4"><section role="dialog" aria-modal="true" aria-labelledby="knowledge-title" className="w-full max-w-xl rounded-2xl bg-white p-6 shadow-2xl sm:p-8"><div className="mb-6 flex justify-between"><div><p className="text-[10px] font-bold uppercase tracking-wider text-blue-700">Conteúdo do negócio</p><h2 id="knowledge-title" className="mt-1 text-xl font-semibold">Nova regra</h2><p className="mt-1 text-xs text-slate-500">O conteúdo será criado como rascunho até aprovação.</p></div><button onClick={onClose} aria-label="Fechar" className="grid size-9 place-items-center rounded-full bg-slate-100">×</button></div><form onSubmit={submit} className="space-y-4"><label className="block text-xs font-semibold text-slate-700">Categoria<input required maxLength={80} className={inputClass} value={category} onChange={(event) => setCategory(event.target.value)} placeholder="Ex.: Horários, políticas, serviços" /></label><label className="block text-xs font-semibold text-slate-700">Pergunta ou tópico<input required maxLength={500} className={inputClass} value={topic} onChange={(event) => setTopic(event.target.value)} placeholder="Ex.: Como funciona o banho?" /></label><label className="block text-xs font-semibold text-slate-700">Resposta ou regra<textarea required maxLength={8000} rows={5} className={inputClass} value={answer} onChange={(event) => setAnswer(event.target.value)} placeholder="Informe a resposta aprovada pelo estabelecimento." /></label>{error && <InlineError message={error} />}<div className="flex justify-end gap-3 border-t border-slate-100 pt-4"><button type="button" onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-600">Cancelar</button><button disabled={busy} className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar rascunho"}</button></div></form></section></div>;
}
