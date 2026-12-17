"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type GuardLimitName, type GuardLimits, type GuardOverview, type GuardTenant } from "@/lib/api";

type Group = { title: string; hint: string; fields: [GuardLimitName, string, string][] };

// [campo, rótulo, unidade]
const GROUPS: Group[] = [
  { title: "Ritmo de envio", hint: "Intervalo aleatório entre mensagens e tempo de “digitando…”.", fields: [["min_gap_ms", "Intervalo mínimo", "ms"], ["max_gap_ms", "Intervalo máximo", "ms"], ["typing_ms_per_char", "Digitação por caractere", "ms"], ["max_typing_ms", "Digitação máxima", "ms"], ["batch_wait_ms", "Espera para juntar mensagens do cliente", "ms"]] },
  { title: "Volume por número", hint: "Conta mensagens enviadas pelo número. A equipe respondendo à mão não é cortada.", fields: [["per_minute", "Por minuto", "msg"], ["per_hour", "Por hora", "msg"], ["per_day", "Por dia", "msg"], ["new_number_days", "Número novo: dias de aquecimento", "dias"], ["new_number_percent", "Número novo: % do limite", "%"]] },
  { title: "Proteção contra laço da IA", hint: "Muitas respostas automáticas ao mesmo contato passam a conversa para a equipe.", fields: [["ai_replies_per_hour", "Respostas da IA por contato/hora", "msg"], ["ai_replies_per_day", "Respostas da IA por contato/dia", "msg"]] },
  { title: "Reengajamento e disjuntor", hint: "Contato proativo é o sinal mais forte de bloqueio. O disjuntor pausa o envio após falhas seguidas.", fields: [["reengagement_per_day", "Reengajamentos por dia (por loja)", "msg"], ["reengagement_min_gap_s", "Intervalo entre reengajamentos", "s"], ["breaker_failures", "Falhas seguidas para pausar", "falhas"]] },
];

const REASON: Record<string, string> = {
  disconnect_401: "Sessão encerrada pelo WhatsApp (401). Volta sozinho quando o número for reconectado.",
  disconnect_403: "Número restrito ou bloqueado (403). Verifique o número antes de liberar.",
  send_failures: "Falhas seguidas no envio. Confira a conexão antes de liberar.",
};

function when(iso: string | null) {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

function LimitInputs({ ranges, values, onChange, placeholders }: { ranges: GuardOverview["ranges"]; values: Record<string, string>; onChange: (name: GuardLimitName, value: string) => void; placeholders?: GuardLimits }) {
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      {GROUPS.map((group) => (
        <fieldset key={group.title} className="rounded-xl border border-slate-100 bg-slate-50 p-4">
          <legend className="px-1 text-xs font-semibold text-slate-800">{group.title}</legend>
          <p className="mb-3 text-[11px] leading-4 text-slate-500">{group.hint}</p>
          <div className="space-y-3">
            {group.fields.map(([name, label, unit]) => {
              const range = ranges[name];
              return (
                <label key={name} className="block text-xs text-slate-600">
                  {label} <span className="text-slate-400">({range.min}–{range.max} {unit})</span>
                  <input type="number" inputMode="numeric" min={range.min} max={range.max} value={values[name] ?? ""} placeholder={placeholders ? String(placeholders[name]) : String(range.default)} onChange={(event) => onChange(name, event.target.value)} className="mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-900" />
                </label>
              );
            })}
          </div>
        </fieldset>
      ))}
    </div>
  );
}

function toPayload(values: Record<string, string>) {
  const payload: Partial<GuardLimits> = {};
  for (const [name, raw] of Object.entries(values)) {
    if (raw.trim() === "") continue;
    const number = Number(raw);
    if (Number.isFinite(number)) payload[name as GuardLimitName] = Math.round(number);
  }
  return payload;
}

function TenantCard({ item, data, onChanged }: { item: GuardTenant; data: GuardOverview; onChanged: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(item.overrides).map(([name, value]) => [name, String(value)])));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const channel = item.channel;
  const paused = Boolean(channel?.send_paused);
  const overrideCount = Object.keys(item.overrides).length;

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setMessage("");
    try { await action(); await onChanged(); setMessage(done); } catch (reason) { setError(reason instanceof Error ? reason.message : "Não foi possível concluir."); } finally { setBusy(false); }
  }

  return (
    <section className={`rounded-2xl border bg-white p-5 ${paused ? "border-rose-200" : "border-slate-200"}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{item.name ?? item.tenant_id}</h3>
          <p className="mt-1 text-xs text-slate-500">
            {channel ? `${channel.connection_status ?? "—"} · ${item.sent_24h} envio(s) em 24h · ${channel.consecutive_send_failures} falha(s) seguida(s)` : "Sem WhatsApp configurado"}
            {overrideCount > 0 ? ` · ${overrideCount} limite(s) próprio(s)` : ""}
          </p>
        </div>
        <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${paused ? "bg-rose-50 text-rose-800" : "bg-blue-50 text-blue-900"}`}>{paused ? "Envio pausado" : "Envio liberado"}</span>
      </div>

      {paused && (
        <div role="alert" className="mt-4 rounded-xl bg-rose-50 p-4 text-xs leading-5 text-rose-800">
          <p className="font-semibold">{REASON[channel?.send_paused_reason ?? ""] ?? "Envio pausado por segurança."}</p>
          <p className="mt-1">Pausado em {when(channel?.send_paused_at ?? null)} · última desconexão {when(channel?.last_disconnect_at ?? null)}{channel?.last_disconnect_reason ? ` (código ${channel.last_disconnect_reason})` : ""}</p>
          <button disabled={busy} onClick={() => void run(() => api.resumePlatformGuardTenant(item.tenant_id), "Envio liberado.")} className="mt-3 rounded-lg bg-rose-700 px-3 py-2.5 text-xs font-semibold text-white disabled:opacity-60">{busy ? "Liberando..." : "Liberar envio"}</button>
        </div>
      )}

      <button onClick={() => setEditing((current) => !current)} className="mt-4 rounded-lg border border-slate-200 px-3 py-2.5 text-xs font-semibold text-slate-700">{editing ? "Fechar limites" : "Limites desta loja"}</button>

      {editing && (
        <div className="mt-4">
          <p className="mb-3 text-xs text-slate-500">Campo vazio usa o padrão da plataforma. Salvar substitui todos os limites próprios desta loja.</p>
          <LimitInputs ranges={data.ranges} values={values} placeholders={data.defaults} onChange={(name, value) => setValues((current) => ({ ...current, [name]: value }))} />
          <div className="mt-4 flex flex-wrap gap-2">
            <button disabled={busy} onClick={() => void run(() => api.updatePlatformGuardTenant(item.tenant_id, toPayload(values)), "Limites da loja salvos.")} className="rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar limites da loja"}</button>
            <button disabled={busy} onClick={() => { setValues({}); void run(() => api.updatePlatformGuardTenant(item.tenant_id, {}), "Loja voltou ao padrão da plataforma."); }} className="rounded-xl border border-slate-200 px-4 py-3 text-sm font-semibold text-slate-700 disabled:opacity-50">Voltar ao padrão</button>
          </div>
        </div>
      )}

      {message && <p role="status" className="mt-4 rounded-lg bg-blue-50 p-3 text-xs text-blue-900">{message}</p>}
      {error && <p role="alert" className="mt-4 rounded-lg bg-rose-50 p-3 text-xs text-rose-800">{error}</p>}
    </section>
  );
}

export default function PlatformWhatsAppGuardPage() {
  const [data, setData] = useState<GuardOverview | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const result = await api.platformGuard();
    setData(result);
    setValues(Object.fromEntries(Object.entries(result.defaults).map(([name, value]) => [name, String(value)])));
  }, []);

  useEffect(() => {
    let active = true;
    api.platformGuard()
      .then((result) => { if (!active) return; setData(result); setValues(Object.fromEntries(Object.entries(result.defaults).map(([name, value]) => [name, String(value)]))); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Não foi possível carregar."); });
    return () => { active = false; };
  }, []);

  async function saveDefaults() {
    setBusy(true); setError(""); setMessage("");
    try { await api.updatePlatformGuardDefaults(toPayload(values)); await load(); setMessage("Padrões da plataforma salvos."); } catch (reason) { setError(reason instanceof Error ? reason.message : "Não foi possível salvar."); } finally { setBusy(false); }
  }

  const paused = data?.tenants.filter((item) => item.channel?.send_paused).length ?? 0;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold text-slate-900">Proteção do WhatsApp</h1>
        <p className="mt-1 text-sm text-slate-500">Limites e saúde dos números conectados. Os valores são heurísticas para reduzir o risco de bloqueio (o WhatsApp não publica limites) e não garantem que o número nunca será bloqueado.</p>
      </header>

      {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
      {!data && !error && <p className="text-sm text-slate-500">Carregando…</p>}

      {data && (
        <>
          {paused > 0 && <p role="alert" className="rounded-xl bg-rose-50 p-4 text-sm font-semibold text-rose-800">{paused} loja(s) com envio pausado. Veja abaixo e libere depois de conferir o número.</p>}

          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="text-sm font-semibold text-slate-900">Padrões da plataforma</h2>
            <p className="mb-4 mt-1 text-xs text-slate-500">Valem para todas as lojas, exceto onde houver limite próprio.</p>
            <LimitInputs ranges={data.ranges} values={values} onChange={(name, value) => setValues((current) => ({ ...current, [name]: value }))} />
            <button disabled={busy} onClick={() => void saveDefaults()} className="mt-4 rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar padrões"}</button>
            {message && <p role="status" className="mt-4 rounded-lg bg-blue-50 p-3 text-xs text-blue-900">{message}</p>}
          </section>

          <div className="space-y-4">
            <h2 className="text-sm font-semibold text-slate-900">Lojas</h2>
            {data.tenants.length === 0 && <p className="text-sm text-slate-500">Nenhuma loja cadastrada.</p>}
            {data.tenants.map((item) => <TenantCard key={item.tenant_id} item={item} data={data} onChanged={load} />)}
          </div>
        </>
      )}
    </div>
  );
}
