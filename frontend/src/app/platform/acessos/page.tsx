"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type SiteVisitsSummary } from "@/lib/api";

type Site = "zuxoia" | "cliente";
type Period = "today" | "last_7_days" | "last_30_days";

const SITE_LABEL: Record<Site, string> = { zuxoia: "Página ZuxoIA", cliente: "Portal do cliente (login)" };
const PERIOD_LABEL: Record<Period, string> = { today: "Hoje", last_7_days: "7 dias", last_30_days: "30 dias" };

function shortDay(iso: string) {
  const [, month, day] = iso.split("-");
  return `${day}/${month}`;
}

function DailyBars({ summary, site }: { summary: SiteVisitsSummary; site: Site }) {
  const values = summary.daily.map((entry) => ({ day: entry.day, visits: entry[`${site}_visits`] }));
  const max = Math.max(1, ...values.map((value) => value.visits));
  return (
    <div>
      <div className="flex h-24 items-end gap-0.5" role="img" aria-label={`Visitas por dia nos últimos 30 dias: ${SITE_LABEL[site]}`}>
        {values.map((value) => (
          <div key={value.day} title={`${shortDay(value.day)}: ${value.visits} visita(s)`} className="flex h-full flex-1 items-end">
            <div className="w-full rounded-sm bg-blue-700" style={{ height: value.visits > 0 ? `${Math.max(4, (value.visits / max) * 100)}%` : "2px", opacity: value.visits > 0 ? 1 : 0.25 }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-slate-500">
        <span>{shortDay(values[0].day)}</span>
        <span>{shortDay(values[values.length - 1].day)}</span>
      </div>
    </div>
  );
}

export default function AccessPage() {
  const [data, setData] = useState<SiteVisitsSummary | null>(null);
  const [error, setError] = useState("");
  const [period, setPeriod] = useState<Period>("last_7_days");
  const load = useCallback(async () => {
    try { setData(await api.platformSiteVisits()); setError(""); } catch (e) { setError(e instanceof Error ? e.message : "Falha ao consultar os acessos."); }
  }, []);
  // Load visit counters after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  const sources = data?.sources[period] ?? [];
  return (
    <>
      <p className="text-xs font-bold uppercase tracking-widest text-blue-700">Administração global</p>
      <h1 className="mt-2 text-3xl font-semibold">Acessos</h1>
      <p className="mt-2 text-sm text-slate-500">Contagem anônima das páginas públicas. Nenhum dado do visitante é guardado, só números.</p>
      {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
      {!data && !error && <p className="mt-6 text-sm text-slate-500">Carregando…</p>}
      {data && (
        <>
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            {(["zuxoia", "cliente"] as const).map((site) => (
              <section key={site} className="rounded-2xl border border-slate-200 bg-white p-5">
                <h2 className="text-sm font-semibold">{SITE_LABEL[site]}</h2>
                <dl className="mt-4 grid grid-cols-3 gap-3">
                  {(["today", "last_7_days", "last_30_days"] as const).map((key) => (
                    <div key={key}>
                      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{PERIOD_LABEL[key]}</dt>
                      <dd className="mt-1 text-2xl font-semibold">{data.sites[site][key].visits}</dd>
                      <dd className="text-xs text-slate-500">{data.sites[site][key].uniques} únicos</dd>
                    </div>
                  ))}
                </dl>
                <div className="mt-5"><DailyBars summary={data} site={site} /></div>
              </section>
            ))}
          </div>

          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-sm font-semibold">De onde vêm os acessos</h2>
              <div className="flex gap-1" role="group" aria-label="Período">
                {(Object.keys(PERIOD_LABEL) as Period[]).map((key) => (
                  <button key={key} type="button" onClick={() => setPeriod(key)} aria-pressed={period === key} className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${period === key ? "bg-blue-50 text-blue-800" : "text-slate-600 hover:bg-slate-50"}`}>{PERIOD_LABEL[key]}</button>
                ))}
              </div>
            </div>
            {sources.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">Nenhum acesso neste período.</p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-slate-500">
                    <tr><th className="py-2 pr-4 font-semibold">Página</th><th className="py-2 pr-4 font-semibold">Origem</th><th className="py-2 pr-4 font-semibold">Campanha</th><th className="py-2 pr-4 text-right font-semibold">Visitas</th><th className="py-2 text-right font-semibold">Únicos</th></tr>
                  </thead>
                  <tbody>
                    {sources.map((item) => (
                      <tr key={`${item.site}|${item.source}|${item.campaign}`} className="border-t border-slate-100">
                        <td className="py-2 pr-4">{SITE_LABEL[item.site]}</td>
                        <td className="py-2 pr-4 font-medium">{item.source}</td>
                        <td className="py-2 pr-4 text-slate-600">{item.campaign || "—"}</td>
                        <td className="py-2 pr-4 text-right">{item.visits}</td>
                        <td className="py-2 text-right">{item.uniques}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="mt-6 rounded-2xl bg-blue-50 p-5 text-sm leading-6 text-blue-900">
            <h2 className="font-semibold">Como usar</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li><strong>Visitas</strong> contam uma vez por sessão do navegador. <strong>Únicos</strong> contam o primeiro acesso do dia em cada navegador.</li>
              <li>Para saber qual post trouxe gente, coloque no link: <code className="rounded bg-white px-1.5 py-0.5 text-xs">https://zuxoia.iadeveloper.cloud/?utm_source=instagram&amp;utm_campaign=reels-natal</code>. Mude a campanha a cada post.</li>
              <li>Sem UTM, a origem é detectada pelo site de onde a pessoa veio (instagram, whatsapp, busca…) ou fica como &ldquo;direto&rdquo;.</li>
              <li>Para não contar os seus próprios acessos, abra uma vez <code className="rounded bg-white px-1.5 py-0.5 text-xs">?notrack=1</code> no link do site em cada navegador seu (<code className="rounded bg-white px-1.5 py-0.5 text-xs">?notrack=0</code> desfaz).</li>
            </ul>
          </section>
        </>
      )}
    </>
  );
}
