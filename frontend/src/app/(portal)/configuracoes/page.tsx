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

function SettingRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-3 last:border-0 last:pb-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-right text-xs font-semibold capitalize text-slate-800">{value}</dd>
    </div>
  );
}
