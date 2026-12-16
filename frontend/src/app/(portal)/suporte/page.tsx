"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type SupportTicket } from "@/lib/api";
import { InlineError, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const statusLabels: Record<SupportTicket["status"], string> = { OPEN: "Aberto", IN_PROGRESS: "Em andamento", RESOLVED: "Resolvido" };
const field = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 focus:ring-4 focus:ring-blue-700/10";

export default function SupportPage() {
  const { tenant } = usePortal();
  const [tickets, setTickets] = useState<SupportTicket[]>([]);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const load = useCallback(async () => {
    if (!tenant) return;
    try {
      setTickets(await api.supportTickets(tenant.tenant_id));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar seus chamados.");
    }
  }, [tenant]);

  // Fetching is an external sync; state changes after the request settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant) return;
    setBusy(true);
    setError("");
    setDone("");
    try {
      await api.createSupportTicket(tenant.tenant_id, { title, description });
      setTitle("");
      setDescription("");
      setDone("Chamado enviado! Nossa equipe vai acompanhar.");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível enviar o chamado.");
    } finally {
      setBusy(false);
    }
  }

  const when = (value: string) => new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short", timeZone: tenant?.timezone }).format(new Date(value));

  return <>
    <PageTitle eyebrow="Fale com a gente" title="Suporte" description="Descreva o problema ou a dúvida. O chamado chega com data e hora para a equipe da plataforma." />
    <div className="grid gap-5 xl:grid-cols-[1fr_1fr]">
      <Panel title="Novo chamado">
        <form onSubmit={submit} className="grid gap-4">
          <label className="text-xs font-semibold text-slate-700">Título
            <input required minLength={3} maxLength={120} className={field} value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Ex.: A IA não respondeu um cliente" />
          </label>
          <label className="text-xs font-semibold text-slate-700">Descrição
            <textarea required minLength={3} maxLength={4000} rows={6} className={field} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Conte o que aconteceu, em qual tela e o que você esperava." />
          </label>
          {error && <InlineError message={error} />}
          {done && <p role="status" className="rounded-xl bg-blue-50 px-4 py-3 text-sm text-blue-800">{done}</p>}
          <div className="flex justify-end"><button disabled={busy || !tenant} className="rounded-xl bg-blue-800 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Enviando..." : "Enviar"}</button></div>
        </form>
      </Panel>
      <Panel title="Seus chamados" subtitle="Os chamados que você abriu neste estabelecimento">
        {tickets.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">Você ainda não abriu nenhum chamado.</p> : <ul className="divide-y divide-slate-100">{tickets.map((ticket) => <li key={ticket.id} className="py-3">
          <div className="flex items-start justify-between gap-3"><p className="text-sm font-semibold text-slate-800">{ticket.title}</p><span className="shrink-0 rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-700">{statusLabels[ticket.status]}</span></div>
          <p className="mt-1 whitespace-pre-line text-xs text-slate-600">{ticket.description}</p>
          <p className="mt-1 text-[11px] text-slate-400">{when(ticket.created_at)}</p>
        </li>)}</ul>}
      </Panel>
    </div>
  </>;
}
