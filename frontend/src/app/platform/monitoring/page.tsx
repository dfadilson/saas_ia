"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type PlatformMonitoring } from "@/lib/api";

export default function MonitoringPage() {
  const [data, setData] = useState<PlatformMonitoring | null>(null); const [error, setError] = useState("");
  const load = useCallback(async () => { try { setData(await api.platformMonitoring()); } catch (e) { setError(e instanceof Error ? e.message : "Falha ao consultar monitoramento."); } }, []);
  // Load monitoring data after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);
  const cards = data ? [["API", data.api_status], ["Banco Supabase", data.database.connected ? `Conectado · ${data.database.latency_ms} ms` : "Indisponível"], ["Tenants ativos", data.active_tenants ?? "—"], ["Canais WhatsApp", data.whatsapp_channels ?? "—"], ["Leads pendentes", data.pending_leads ?? "—"], ["Erros de IA hoje", data.ai_errors_today ?? "—"], ["Ambiente", data.app_env ?? "API"]] : [];
  return <><p className="text-xs font-bold uppercase tracking-widest text-blue-700">Administração global</p><h1 className="mt-2 text-3xl font-semibold">Monitoramento</h1><p className="mt-2 text-sm text-slate-500">Estado da API e serviços conectados.</p>{error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}<div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{cards.map(([label, value]) => <section key={label} className="rounded-2xl border border-slate-200 bg-white p-5"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p><p className="mt-3 text-2xl font-semibold">{value}</p></section>)}</div></>;
}
