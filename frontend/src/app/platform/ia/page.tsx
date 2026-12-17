"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type AiUsageCounts, type AiUsageSummary } from "@/lib/api";

type Period = "today" | "last_7_days" | "last_30_days";

const PERIOD_LABEL: Record<Period, string> = { today: "Hoje", last_7_days: "7 dias", last_30_days: "30 dias" };
const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const count = new Intl.NumberFormat("pt-BR");

function tokens(value: number) {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2).replace(".", ",")} mi`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1).replace(".", ",")} mil`;
  return count.format(value);
}

function shortDay(iso: string) {
  const [, month, day] = iso.split("-");
  return `${day}/${month}`;
}

// What the failure code usually means, so the owner knows what to do without reading logs.
function explainError(code: string | null) {
  if (code === "402") return "Os créditos do Gemini acabaram. Adicione saldo em aistudio.google.com/billing (projeto da chave usada no Easypanel).";
  if (code === "429") return "O limite de requisições do Gemini foi atingido. Aguarde alguns minutos ou aumente o limite no Google AI Studio.";
  if (code === "401" || code === "403") return "A chave do Gemini está inválida ou sem permissão. Confira GEMINI_API_KEY no Easypanel.";
  if (code && /^5\d\d$/.test(code)) return "O Gemini está instável no momento. Costuma voltar sozinho.";
  return "Veja os logs do fastapi (whatsapp_agent_failed) para o detalhe.";
}

function Bars({ summary }: { summary: AiUsageSummary }) {
  const max = Math.max(1, ...summary.daily.map((entry) => entry.total_tokens));
  return (
    <div>
      <div className="flex h-24 items-end gap-0.5" role="img" aria-label="Tokens de IA por dia nos últimos 30 dias">
        {summary.daily.map((entry) => (
          <div key={entry.day} title={`${shortDay(entry.day)}: ${tokens(entry.total_tokens)} tokens · ${brl.format(entry.cost_brl)}${entry.errors ? ` · ${entry.errors} erro(s)` : ""}`} className="flex h-full flex-1 items-end">
            <div className={`w-full rounded-sm ${entry.errors > 0 ? "bg-rose-50 border border-rose-800" : "bg-blue-700"}`} style={{ height: entry.total_tokens > 0 ? `${Math.max(4, (entry.total_tokens / max) * 100)}%` : "2px", opacity: entry.total_tokens > 0 || entry.errors > 0 ? 1 : 0.25 }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-slate-500">
        <span>{shortDay(summary.daily[0].day)}</span>
        <span>{shortDay(summary.daily[summary.daily.length - 1].day)}</span>
      </div>
    </div>
  );
}

function Totals({ label, data }: { label: string; data: AiUsageCounts }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-3 text-2xl font-semibold">{brl.format(data.cost_brl)}</p>
      <p className="mt-1 text-sm text-slate-600">{tokens(data.total_tokens)} tokens</p>
      <p className="text-xs text-slate-500">{count.format(data.calls)} chamadas{data.errors > 0 ? ` · ${data.errors} erro(s)` : ""}</p>
    </section>
  );
}

export default function AiUsagePage() {
  const [data, setData] = useState<AiUsageSummary | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try { setData(await api.platformAiUsage()); setError(""); } catch (e) { setError(e instanceof Error ? e.message : "Falha ao consultar o consumo de IA."); }
  }, []);
  // Load AI usage after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  return (
    <>
      <p className="text-xs font-bold uppercase tracking-widest text-blue-700">Administração global</p>
      <h1 className="mt-2 text-3xl font-semibold">Consumo de IA</h1>
      <p className="mt-2 text-sm text-slate-500">Tokens e custo estimado do Gemini por estabelecimento. Só números: o conteúdo das conversas não é guardado aqui.</p>
      {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
      {!data && !error && <p className="mt-6 text-sm text-slate-500">Carregando…</p>}
      {data && (
        <>
          {data.totals.today.errors > 0 && (
            <div role="alert" className="mt-6 rounded-2xl bg-rose-50 p-5 text-sm leading-6 text-rose-800">
              <p className="font-semibold">A IA falhou {data.totals.today.errors} {data.totals.today.errors === 1 ? "vez" : "vezes"} hoje.</p>
              <p className="mt-1">{explainError(data.last_error?.code ?? null)}</p>
              {data.last_error && <p className="mt-1 text-xs">Último erro: {new Date(data.last_error.at).toLocaleString("pt-BR")}{data.last_error.code ? ` · código ${data.last_error.code}` : ""}</p>}
            </div>
          )}

          <div className="mt-6 grid gap-4 sm:grid-cols-3">
            {(Object.keys(PERIOD_LABEL) as Period[]).map((key) => <Totals key={key} label={PERIOD_LABEL[key]} data={data.totals[key]} />)}
          </div>

          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="text-sm font-semibold">Tokens por dia (30 dias)</h2>
            <div className="mt-4"><Bars summary={data} /></div>
          </section>

          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="text-sm font-semibold">Por estabelecimento (30 dias)</h2>
            {data.tenants.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">Nenhum uso de IA registrado ainda. Os números aparecem a partir das próximas conversas.</p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-slate-500">
                    <tr><th className="py-2 pr-4 font-semibold">Estabelecimento</th><th className="py-2 pr-4 text-right font-semibold">Chamadas</th><th className="py-2 pr-4 font-semibold">Conversa · áudio · foto</th><th className="py-2 pr-4 text-right font-semibold">Tokens</th><th className="py-2 pr-4 text-right font-semibold">Custo estimado</th><th className="py-2 text-right font-semibold">Erros</th></tr>
                  </thead>
                  <tbody>
                    {data.tenants.map((item) => (
                      <tr key={item.tenant_id} className="border-t border-slate-100">
                        <td className="py-2 pr-4 font-medium">{item.name}</td>
                        <td className="py-2 pr-4 text-right">{count.format(item.calls)}</td>
                        <td className="py-2 pr-4 text-slate-600">{item.calls_by_kind.chat} · {item.calls_by_kind.audio} · {item.calls_by_kind.image}</td>
                        <td className="py-2 pr-4 text-right">{tokens(item.total_tokens)}</td>
                        <td className="py-2 pr-4 text-right">{brl.format(item.cost_brl)}</td>
                        <td className="py-2 text-right">{item.errors}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="mt-6 rounded-2xl bg-blue-50 p-5 text-sm leading-6 text-blue-900">
            <h2 className="font-semibold">Como ler</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li>Uma mensagem do cliente pode gerar várias <strong>chamadas</strong> à IA (ela consulta serviços, preço e agenda antes de responder).</li>
              <li>O custo é uma <strong>estimativa</strong>: US$ {data.pricing.input_usd_per_million.toFixed(2)} por milhão de tokens de entrada, US$ {data.pricing.output_usd_per_million.toFixed(2)} por milhão de saída e R$ {data.pricing.usd_brl_rate.toFixed(2)} por dólar. Para ajustar, mude <code className="rounded bg-white px-1.5 py-0.5 text-xs">AI_PRICE_INPUT_USD_PER_MILLION</code>, <code className="rounded bg-white px-1.5 py-0.5 text-xs">AI_PRICE_OUTPUT_USD_PER_MILLION</code> e <code className="rounded bg-white px-1.5 py-0.5 text-xs">AI_USD_BRL_RATE</code> no Easypanel (variáveis de runtime do fastapi).</li>
              <li>O saldo restante dos créditos não aparece aqui: ele só existe no Google AI Studio.</li>
              <li>Os números começam a ser contados a partir do deploy deste bloco.</li>
            </ul>
          </section>
        </>
      )}
    </>
  );
}
