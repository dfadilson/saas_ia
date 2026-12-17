"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";
import { PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";
import { WhatsAppConnectionPanel } from "@/components/whatsapp-connection";

type TotpSetup = { id: string; qr: string; secret: string };

export default function SettingsPage() {
  const { tenant, userEmail } = usePortal();
  const [aal, setAal] = useState("—");
  const [factor, setFactor] = useState("");
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    async function loadMfa() {
      const client = createClient();
      const [{ data: assurance }, { data: factors }] = await Promise.all([
        client.auth.mfa.getAuthenticatorAssuranceLevel(),
        client.auth.mfa.listFactors(),
      ]);
      if (!active) return;
      setAal(assurance?.currentLevel ?? "aal1");
      setFactor(factors?.totp.find((item) => item.status === "verified")?.id ?? "");
    }
    void loadMfa();
    return () => {
      active = false;
    };
  }, []);

  async function beginSetup() {
    setBusy(true);
    setError("");
    setMessage("");
    const client = createClient();
    const { data: existing } = await client.auth.mfa.listFactors();
    for (const stale of existing?.totp.filter((item) => item.status !== "verified") ?? []) {
      await client.auth.mfa.unenroll({ factorId: stale.id });
    }
    const { data, error: enrollError } = await client.auth.mfa.enroll({
      factorType: "totp",
      friendlyName: "ZuxoIA TOTP",
    });
    if (enrollError) setError(enrollError.message);
    else setSetup({ id: data.id, qr: data.totp.qr_code, secret: data.totp.secret });
    setBusy(false);
  }

  async function verifySetup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!setup) return;
    setBusy(true);
    setError("");
    const { error: verifyError } = await createClient().auth.mfa.challengeAndVerify({
      factorId: setup.id,
      code,
    });
    if (verifyError) setError("Código inválido ou expirado. Tente novamente.");
    else {
      setFactor(setup.id);
      setAal("aal2");
      setSetup(null);
      setCode("");
      setMessage("Autenticação TOTP ativada para sua conta.");
    }
    setBusy(false);
  }

  return (
    <>
      <PageTitle
        eyebrow="Conta e estabelecimento"
        title="Configurações"
        description="Consulte o espaço de trabalho e gerencie a verificação adicional da sua conta."
      />
      <div className="grid gap-5 xl:grid-cols-2">
        <Panel title="Estabelecimento ativo" subtitle="Contexto validado pelo backend">
          <dl className="space-y-4">
            <SettingRow label="Nome" value={tenant?.tenant_name ?? "—"} />
            <SettingRow label="Vertical" value={tenant?.vertical_type ?? "—"} />
            <SettingRow label="Seu papel" value={tenant?.role?.replaceAll("_", " ") ?? "—"} />
            <SettingRow
              label="Módulos ativos"
              value={
                Object.entries(tenant?.enabled_modules ?? {})
                  .filter(([, enabled]) => enabled)
                  .map(([module]) => module.replaceAll("_", " "))
                  .join(", ") || "Nenhum"
              }
            />
          </dl>
        </Panel>
        <Panel title="Segurança da conta" subtitle="MFA TOTP para operações administrativas">
          <dl className="mb-5 space-y-4">
            <SettingRow label="Usuário" value={userEmail || "Conta autenticada"} />
            <SettingRow label="Nível atual" value={aal.toUpperCase()} />
            <SettingRow label="Fator TOTP verificado" value={factor ? "Ativo" : "Não configurado"} />
          </dl>
          {factor ? (
            <p className="rounded-xl bg-blue-50 p-4 text-sm leading-6 text-blue-900">
              O fator TOTP está ativo. O backend continua sendo a autoridade para exigir AAL2 nas rotas sensíveis.
            </p>
          ) : setup ? (
            <form onSubmit={verifySetup} className="space-y-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-sm font-semibold">Leia o QR code no aplicativo autenticador e confirme o código:</p>
              <img
                src={setup.qr}
                alt="QR code TOTP"
                width={160}
                height={160}
                className="mx-auto size-40 rounded-lg border bg-white p-2"
              />
              <p className="break-all rounded-lg bg-white p-3 font-mono text-xs">{setup.secret}</p>
              <input
                required
                pattern="[0-9]{6}"
                maxLength={6}
                inputMode="numeric"
                autoComplete="one-time-code"
                value={code}
                onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                placeholder="Código de seis dígitos"
                className="w-full rounded-xl border border-slate-200 bg-white p-3 text-center font-mono tracking-[.3em]"
              />
              <button disabled={busy} className="w-full rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white">
                {busy ? "Verificando..." : "Ativar TOTP"}
              </button>
            </form>
          ) : (
            <button
              disabled={busy}
              onClick={() => void beginSetup()}
              className="rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50"
            >
              {busy ? "Preparando configuração..." : "Configurar TOTP"}
            </button>
          )}
          {error && (
            <p role="alert" className="mt-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
              {error}
            </p>
          )}
          {message && (
            <p role="status" className="mt-4 rounded-lg bg-blue-50 p-3 text-sm text-blue-800">
              {message}
            </p>
          )}
        </Panel>
        <AssistantSettingsPanel />
        <PickupPricePanel />
        <PickupTogetherPanel />
        <BusinessHoursPanel />
        <WhatsAppConnectionPanel />
      </div>
    </>
  );
}

const resumeOptions: { value: string; label: string }[] = [
  { value: "", label: "Nunca reativar automaticamente" },
  { value: "10", label: "Após 10 minutos sem atividade" },
  { value: "30", label: "Após 30 minutos sem atividade" },
  { value: "1440", label: "Após 24 horas sem atividade" },
];

function AssistantSettingsPanel() {
  const { tenant } = usePortal();
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const [resume, setResume] = useState("");
  const [buffer, setBuffer] = useState("10");
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (!tenant) return;
    let active = true;
    api.tenantSettings(tenant.tenant_id).then((settings) => {
      if (!active) return;
      setResume(settings.ai_auto_resume_minutes ? String(settings.ai_auto_resume_minutes) : "");
      setBuffer(String(settings.appointment_buffer_minutes));
      setLoaded(true);
    }).catch((cause: unknown) => {
      if (active) setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível carregar as configurações." });
    });
    return () => { active = false; };
  }, [tenant]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const minutes = Number(buffer);
    if (!Number.isInteger(minutes) || minutes < 0 || minutes > 120) {
      setFeedback({ kind: "error", text: "O intervalo deve ser um número inteiro entre 0 e 120 minutos." });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      await api.updateTenantSettings(tenant.tenant_id, { ai_auto_resume_minutes: resume ? Number(resume) : null, appointment_buffer_minutes: minutes });
      setFeedback({ kind: "saved", text: "Configurações salvas." });
    } catch (cause) {
      setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  if (!tenant || !canManage) return null;
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 disabled:opacity-60";
  return (
    <Panel title="Atendimento e agenda" subtitle="Reativação da IA e intervalo entre clientes">
      <form onSubmit={save} className="space-y-4">
        <label className="block text-xs font-semibold">Reativar a IA em conversas com atendimento humano
          <select disabled={!loaded || busy} className={field} value={resume} onChange={(event) => { setResume(event.target.value); setFeedback(null); }}>
            {resumeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
          <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">Vale para conversas sem nenhuma mensagem pelo prazo escolhido: quando o cliente escrever de novo, a IA volta a responder.</span>
        </label>
        <label className="block text-xs font-semibold">Intervalo entre clientes (minutos)
          <input type="number" min={0} max={120} disabled={!loaded || busy} className={field} value={buffer} onChange={(event) => { setBuffer(event.target.value); setFeedback(null); }} />
          <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">Tempo reservado após cada atendimento para atrasos. Ex.: cliente das 14h às 15h com 10 minutos libera o próximo às 15h10.</span>
        </label>
        <button disabled={!loaded || busy} className="rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar configurações"}</button>
        {feedback && <p role={feedback.kind === "error" ? "alert" : "status"} className={`rounded-lg p-3 text-sm ${feedback.kind === "error" ? "bg-rose-50 text-rose-800" : "bg-blue-50 text-blue-800"}`}>{feedback.text}</p>}
      </form>
    </Panel>
  );
}

function centsToField(cents: number | null | undefined): string {
  return cents ? (cents / 100).toFixed(2).replace(".", ",") : "";
}

// Empty means no charge (null); otherwise a positive or zero amount in reais with up to two decimals.
function fieldToCents(value: string): number | null | "invalid" {
  const text = value.trim().replace("R$", "").trim().replace(/\./g, "").replace(",", ".");
  if (!text) return null;
  if (!/^\d+(\.\d{1,2})?$/.test(text)) return "invalid";
  const cents = Math.round(Number(text) * 100);
  return cents <= 100000000 ? cents : "invalid";
}

function PickupTogetherPanel() {
  const { tenant } = usePortal();
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const available = Boolean(tenant && tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pickup_delivery === true);
  const [together, setTogether] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (!tenant || !canManage || !available) return;
    let active = true;
    api.tenantSettings(tenant.tenant_id).then((settings) => {
      if (active) setTogether(settings.pickup_group_together === true);
    }).catch((cause: unknown) => {
      if (active) setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível carregar a configuração." });
    });
    return () => { active = false; };
  }, [tenant, canManage, available]);

  async function choose(value: boolean) {
    if (!tenant || !canManage || busy || together === value) return;
    setBusy(true);
    setFeedback(null);
    try {
      const saved = await api.updateTenantSettings(tenant.tenant_id, { pickup_group_together: value });
      setTogether(saved.pickup_group_together === true);
      setFeedback({ kind: "saved", text: value ? "Pets do mesmo pedido agora são buscados e entregues juntos." : "Cada pet agora tem a sua busca e entrega." });
    } catch (cause) {
      setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  if (!tenant || !canManage || !available) return null;
  const option = (value: boolean, label: string) => (
    <button type="button" role="radio" aria-checked={together === value} disabled={together === null || busy} onClick={() => void choose(value)} className={`rounded-xl border px-5 py-3 text-sm font-semibold disabled:opacity-60 ${together === value ? "border-blue-800 bg-blue-50 text-blue-900" : "border-slate-200 bg-white text-slate-700"}`}>{label}</button>
  );
  return (
    <Panel title="Pets do mesmo cliente na mesma viagem" subtitle="Quando um cliente agenda 2 ou mais pets de uma vez">
      <p className="text-sm leading-6 text-slate-600">Buscar e entregar os pets do mesmo pedido juntos? Com &quot;Sim&quot;, o motorista busca todos antes do primeiro atendimento e entrega todos depois do último (ex.: pets às 15h e 16h: busca às 14h40 e entrega às 17h20), conta como uma parada e o leva e traz é cobrado uma vez. Com &quot;Não&quot;, cada pet tem a sua busca e entrega e o valor é cobrado por pet.</p>
      <div role="radiogroup" aria-label="Buscar e entregar os pets juntos" className="mt-4 flex gap-3">
        {option(true, "Sim")}
        {option(false, "Não")}
      </div>
      {feedback && <p role={feedback.kind === "error" ? "alert" : "status"} className={`mt-4 rounded-lg p-3 text-sm ${feedback.kind === "error" ? "bg-rose-50 text-rose-800" : "bg-blue-50 text-blue-800"}`}>{feedback.text}</p>}
    </Panel>
  );
}

function PickupPricePanel() {
  const { tenant } = usePortal();
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const available = Boolean(tenant && tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pickup_delivery === true);
  const [pickupOnly, setPickupOnly] = useState("");
  const [deliveryOnly, setDeliveryOnly] = useState("");
  const [both, setBoth] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (!tenant || !canManage || !available) return;
    let active = true;
    api.tenantSettings(tenant.tenant_id).then((settings) => {
      if (!active) return;
      setPickupOnly(centsToField(settings.pickup_price_cents));
      setDeliveryOnly(centsToField(settings.delivery_price_cents));
      setBoth(centsToField(settings.pickup_delivery_price_cents));
      setLoaded(true);
    }).catch((cause: unknown) => {
      if (active) setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível carregar os preços." });
    });
    return () => { active = false; };
  }, [tenant, canManage, available]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const values = [fieldToCents(pickupOnly), fieldToCents(deliveryOnly), fieldToCents(both)];
    if (values.includes("invalid")) {
      setFeedback({ kind: "error", text: "Use valores em reais, como 15 ou 15,50. Deixe vazio para não cobrar." });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      await api.updateTenantSettings(tenant.tenant_id, { pickup_price_cents: values[0] as number | null, delivery_price_cents: values[1] as number | null, pickup_delivery_price_cents: values[2] as number | null });
      setFeedback({ kind: "saved", text: "Preços do leva e traz salvos. A IA já soma esses valores ao serviço." });
    } catch (cause) {
      setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  if (!tenant || !canManage || !available) return null;
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 disabled:opacity-60";
  return (
    <Panel title="Preços do leva e traz" subtitle="Valor cobrado por tipo de transporte, somado ao serviço pela IA">
      <form onSubmit={save} className="space-y-4">
        <label className="block text-xs font-semibold">Só busca (R$)
          <input inputMode="decimal" placeholder="Sem custo" disabled={!loaded || busy} className={field} value={pickupOnly} onChange={(event) => { setPickupOnly(event.target.value); setFeedback(null); }} />
          <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">Buscamos o pet em casa e o cliente retira no estabelecimento.</span>
        </label>
        <label className="block text-xs font-semibold">Só entrega (R$)
          <input inputMode="decimal" placeholder="Sem custo" disabled={!loaded || busy} className={field} value={deliveryOnly} onChange={(event) => { setDeliveryOnly(event.target.value); setFeedback(null); }} />
          <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">O cliente traz o pet e entregamos em casa depois do serviço.</span>
        </label>
        <label className="block text-xs font-semibold">Busca e entrega (R$)
          <input inputMode="decimal" placeholder="Sem custo" disabled={!loaded || busy} className={field} value={both} onChange={(event) => { setBoth(event.target.value); setFeedback(null); }} />
          <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">Buscamos e entregamos. Pode ser diferente da soma dos dois valores acima (ex.: desconto). Campo vazio ou zero significa sem custo.</span>
        </label>
        <button disabled={!loaded || busy} className="rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar preços"}</button>
        {feedback && <p role={feedback.kind === "error" ? "alert" : "status"} className={`rounded-lg p-3 text-sm ${feedback.kind === "error" ? "bg-rose-50 text-rose-800" : "bg-blue-50 text-blue-800"}`}>{feedback.text}</p>}
      </form>
    </Panel>
  );
}

const weekdayLabels = ["Domingo", "Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado"];
const leadOptions: { value: string; label: string }[] = [
  { value: "0", label: "Sem regra extra (o atendimento só precisa terminar até o fechamento)" },
  { value: "15", label: "15 minutos antes do fechamento" },
  { value: "30", label: "30 minutos antes do fechamento" },
  { value: "60", label: "1 hora antes do fechamento" },
  { value: "120", label: "2 horas antes do fechamento" },
];
type DayForm = { open: boolean; opens: string; closes: string };

function defaultDays(): DayForm[] {
  return weekdayLabels.map((_, weekday) => ({ open: weekday !== 0, opens: "09:00", closes: "18:00" }));
}

function BusinessHoursPanel() {
  const { tenant } = usePortal();
  const canManage = tenant ? ["TENANT_ADMIN", "MANAGER"].includes(tenant.role) : false;
  const [days, setDays] = useState<DayForm[]>(defaultDays);
  const [lead, setLead] = useState("0");
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "saved" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (!tenant || !canManage) return;
    let active = true;
    Promise.all([api.businessHours(tenant.tenant_id), api.tenantSettings(tenant.tenant_id)]).then(([rows, settings]) => {
      if (!active) return;
      const next = defaultDays();
      for (const row of rows) {
        if (row.weekday < 0 || row.weekday > 6) continue;
        next[row.weekday] = row.is_closed ? { ...next[row.weekday], open: false } : { open: true, opens: (row.opens_at ?? "09:00").slice(0, 5), closes: (row.closes_at ?? "18:00").slice(0, 5) };
      }
      setDays(next);
      setLead(String(settings.last_booking_lead_minutes ?? 0));
      setLoaded(true);
    }).catch((cause: unknown) => {
      if (active) setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível carregar os horários." });
    });
    return () => { active = false; };
  }, [tenant, canManage]);

  function change(weekday: number, patch: Partial<DayForm>) {
    setDays((current) => current.map((day, index) => (index === weekday ? { ...day, ...patch } : day)));
    setFeedback(null);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !canManage) return;
    const invalid = days.findIndex((day) => day.open && (!day.opens || !day.closes || day.closes <= day.opens));
    if (invalid >= 0) {
      setFeedback({ kind: "error", text: `${weekdayLabels[invalid]}: informe a abertura e um fechamento depois dela, ou marque "Não trabalhamos".` });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      await api.replaceBusinessHours(tenant.tenant_id, days.map((day, weekday) => day.open ? { weekday, opens_at: day.opens, closes_at: day.closes, is_closed: false } : { weekday, opens_at: null, closes_at: null, is_closed: true }));
      await api.updateTenantSettings(tenant.tenant_id, { last_booking_lead_minutes: Number(lead) });
      setFeedback({ kind: "saved", text: "Horário de funcionamento salvo. A agenda e a IA já usam as novas regras." });
    } catch (cause) {
      setFeedback({ kind: "error", text: cause instanceof Error ? cause.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  if (!tenant || !canManage) return null;
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm outline-none focus:border-blue-700 disabled:opacity-60";
  const timeField = "w-28 rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-sm outline-none focus:border-blue-700 disabled:opacity-50";
  return (
    <Panel title="Horário de funcionamento" subtitle="Dias e horários em que a agenda e a IA aceitam agendamentos">
      <form onSubmit={save} className="space-y-4">
        <ul className="divide-y divide-slate-100">
          {days.map((day, weekday) => (
            <li key={weekday} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
              <span className="w-32 text-sm font-semibold text-slate-800">{weekdayLabels[weekday]}</span>
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input type="checkbox" disabled={!loaded || busy} checked={!day.open} onChange={(event) => change(weekday, { open: !event.target.checked })} />
                Não trabalhamos
              </label>
              <span className={`flex items-center gap-2 text-xs text-slate-600 ${day.open ? "" : "invisible"}`}>
                <input type="time" aria-label={`Abertura de ${weekdayLabels[weekday]}`} disabled={!loaded || busy || !day.open} className={timeField} value={day.opens} onChange={(event) => change(weekday, { opens: event.target.value })} />
                às
                <input type="time" aria-label={`Fechamento de ${weekdayLabels[weekday]}`} disabled={!loaded || busy || !day.open} className={timeField} value={day.closes} onChange={(event) => change(weekday, { closes: event.target.value })} />
              </span>
            </li>
          ))}
        </ul>
        <label className="block text-xs font-semibold">Marcar o último cliente do dia
          <select disabled={!loaded || busy} className={field} value={lead} onChange={(event) => { setLead(event.target.value); setFeedback(null); }}>
            {leadOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
          <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">Ex.: fechando às 18h e escolhendo &ldquo;1 hora antes&rdquo;, o último atendimento começa às 17h. Vale para a agenda e para a IA.</span>
        </label>
        <button disabled={!loaded || busy} className="rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar horário de funcionamento"}</button>
        {feedback && <p role={feedback.kind === "error" ? "alert" : "status"} className={`rounded-lg p-3 text-sm ${feedback.kind === "error" ? "bg-rose-50 text-rose-800" : "bg-blue-50 text-blue-800"}`}>{feedback.text}</p>}
      </form>
    </Panel>
  );
}

function SettingRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-3 last:border-0 last:pb-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-right text-xs font-semibold capitalize text-slate-800">{value}</dd>
    </div>
  );
}
