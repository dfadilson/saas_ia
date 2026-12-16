"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type SupportTicket } from "@/lib/api";

const statusLabels: Record<SupportTicket["status"], string> = { OPEN: "Aberto", IN_PROGRESS: "Em andamento", RESOLVED: "Resolvido" };
const when = (value: string) => new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo" }).format(new Date(value));

export default function PlatformSupportPage() {
  const [tickets, setTickets] = useState<SupportTicket[] | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<"ALL" | SupportTicket["status"]>("ALL");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    try {
      setTickets(await api.platformSupportTickets());
      setError("");
    } catch (cause) {
      setTickets([]);
      setError(cause instanceof Error ? cause.message : "Falha ao carregar os chamados.");
    }
  }, []);
  // Load the tickets after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  async function change(ticket: SupportTicket, status: SupportTicket["status"]) {
    setBusy(ticket.id);
    try {
      const updated = await api.updatePlatformSupportTicket(ticket.id, status);
      setTickets((current) => (current ?? []).map((item) => item.id === ticket.id ? { ...item, status: updated.status } : item));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível atualizar o chamado.");
    } finally {
      setBusy("");
    }
  }

  const visible = (tickets ?? []).filter((ticket) => filter === "ALL" || ticket.status === filter);
  const open = (tickets ?? []).filter((ticket) => ticket.status === "OPEN").length;
  return <>
    <p className="text-xs font-bold uppercase tracking-widest text-blue-700">Administração global</p>
    <h1 className="mt-2 text-3xl font-semibold">Suporte</h1>
    <p className="mt-2 text-sm text-slate-500">Chamados abertos pelos estabelecimentos, com data e hora. {tickets ? `${open} aberto(s).` : ""}</p>
    {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
    <div className="mt-5 flex flex-wrap gap-2">{(["ALL", "OPEN", "IN_PROGRESS", "RESOLVED"] as const).map((value) => <button key={value} type="button" onClick={() => setFilter(value)} className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${filter === value ? "border-blue-700 bg-blue-50 text-blue-800" : "border-slate-200 bg-white text-slate-600"}`}>{value === "ALL" ? "Todos" : statusLabels[value]}</button>)}</div>
    <div className="mt-5 space-y-3">
      {tickets === null ? <div className="h-24 animate-pulse rounded-2xl bg-slate-100" /> : visible.length === 0 ? <p className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">Nenhum chamado por aqui.</p> : visible.map((ticket) => <section key={ticket.id} className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0"><p className="text-sm font-semibold text-slate-900">{ticket.title}</p><p className="mt-0.5 text-xs text-slate-500">{ticket.tenant_name ?? "—"} · {ticket.created_by_email ?? "usuário"} · {when(ticket.created_at)}</p></div>
          <select aria-label="Status do chamado" disabled={busy === ticket.id} value={ticket.status} onChange={(event) => void change(ticket, event.target.value as SupportTicket["status"])} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">
            {(Object.keys(statusLabels) as SupportTicket["status"][]).map((value) => <option key={value} value={value}>{statusLabels[value]}</option>)}
          </select>
        </div>
        <p className="mt-3 whitespace-pre-line text-sm text-slate-700">{ticket.description}</p>
      </section>)}
    </div>
  </>;
}
