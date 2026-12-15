"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ApiError, api } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";

type AuthStep = "credentials" | "challenge" | "enroll";

export function LoginForm() {
  const router = useRouter();
  const [step, setStep] = useState<AuthStep>("credentials");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [factorId, setFactorId] = useState("");
  const [qrCode, setQrCode] = useState("");
  const [manualSecret, setManualSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function postLoginPath() { return typeof window !== "undefined" && window.location.hostname === "app.iadeveloper.cloud" ? "/platform/tenants" : "/dashboard"; }

  async function preparePortal() {
    const client = createClient();
    const profile = await api.me();
    const requiresMfa = profile.platform_roles.includes("PLATFORM_OWNER") || profile.tenant_memberships.some((membership) => membership.role === "TENANT_ADMIN");
    const { data: assurance, error: assuranceError } = await client.auth.mfa.getAuthenticatorAssuranceLevel();
    if (assuranceError) throw assuranceError;
    if (assurance.currentLevel !== "aal2" && (requiresMfa || assurance.nextLevel === "aal2")) {
      const { data: factors, error: factorsError } = await client.auth.mfa.listFactors();
      if (factorsError) throw factorsError;
      const verifiedTotp = factors.totp.find((factor) => factor.status === "verified");
      if (verifiedTotp) {
        setFactorId(verifiedTotp.id);
        setStep("challenge");
        return;
      }
      if (requiresMfa) {
        const unverifiedTotp = factors.totp.filter((factor) => factor.status !== "verified");
        for (const stale of unverifiedTotp) {
          await client.auth.mfa.unenroll({ factorId: stale.id });
        }
        const { data: enrollment, error: enrollmentError } = await client.auth.mfa.enroll({ factorType: "totp", friendlyName: "ZuxoIA TOTP" });
        if (enrollmentError) throw enrollmentError;
        setFactorId(enrollment.id);
        setQrCode(enrollment.totp.qr_code);
        setManualSecret(enrollment.totp.secret);
        setStep("enroll");
        return;
      }
    }
    router.replace(postLoginPath());
    router.refresh();
  }

  async function handleCredentials(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const { error: signInError } = await createClient().auth.signInWithPassword({ email: email.trim(), password });
    if (signInError) {
      setError("E-mail ou senha inválidos. Confira os dados e tente novamente.");
      setBusy(false);
      return;
    }
    try {
      await preparePortal();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 403) setError(cause.message);
      else setError(cause instanceof Error ? cause.message : "Não foi possível validar seu acesso.");
    } finally {
      setBusy(false);
    }
  }

  async function handleMfa(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code)) {
      setError("Informe o código de seis dígitos do aplicativo autenticador.");
      return;
    }
    setBusy(true);
    setError("");
    const client = createClient();
    const { error: verifyError } = await client.auth.mfa.challengeAndVerify({ factorId, code });
    if (verifyError) {
      setError("Código inválido ou expirado. Gere um novo código no autenticador e tente novamente.");
      setBusy(false);
      return;
    }
    const { data: assurance } = await client.auth.mfa.getAuthenticatorAssuranceLevel();
    if (assurance?.currentLevel !== "aal2") {
      setError("O Supabase Auth não confirmou o nível MFA necessário. Tente novamente.");
      setBusy(false);
      return;
    }
    router.replace(postLoginPath());
    router.refresh();
  }

  const inputClass = "mt-2 w-full rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm outline-none transition placeholder:text-slate-400 focus:border-blue-700 focus:ring-4 focus:ring-blue-700/10";

  return <>
    <div className="mb-8"><p className="text-xs font-bold uppercase tracking-[.16em] text-blue-700">Portal do estabelecimento</p><h2 className="mt-3 text-3xl font-semibold tracking-tight text-slate-900">{step === "credentials" ? "Boas-vindas" : step === "challenge" ? "Confirme sua identidade" : "Configure seu MFA"}</h2><p className="mt-2 text-sm leading-6 text-slate-500">{step === "credentials" ? "Entre para acompanhar a rotina do seu estabelecimento." : step === "challenge" ? "Digite o código atual do seu aplicativo autenticador." : "Administradores precisam de TOTP para acessar operações protegidas."}</p></div>
    {step === "credentials" ? <form onSubmit={handleCredentials} className="space-y-5">
      <label className="block text-sm font-medium text-slate-700">E-mail<input className={inputClass} type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="usuario@iadeveloper.cloud" /></label>
      <label className="block text-sm font-medium text-slate-700">Senha<input className={inputClass} type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} placeholder="Sua senha" /></label>
      {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</p>}
      <button disabled={busy} className="w-full rounded-xl bg-blue-800 px-4 py-3.5 text-sm font-semibold text-white transition hover:bg-blue-900 disabled:cursor-wait disabled:opacity-60">{busy ? "Verificando acesso..." : "Entrar no portal"}</button>
      <p className="text-center text-xs leading-5 text-slate-400">A autenticação é protegida pelo Supabase Auth. O acesso aos dados é validado pelo backend.</p>
    </form> : <form onSubmit={handleMfa} className="space-y-5">
      {step === "enroll" && <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4"><p className="text-sm font-semibold">1. Adicione o fator TOTP</p><p className="mt-1 text-xs leading-5 text-slate-500">Leia o QR code em um aplicativo autenticador. Se não puder escanear, use a chave manual.</p>{qrCode && <img src={qrCode} alt="QR code para configurar o autenticador TOTP" width={160} height={160} className="mx-auto my-4 size-40 rounded-lg border bg-white p-2" />}<p className="break-all rounded-lg bg-white px-3 py-2 font-mono text-xs text-slate-700">{manualSecret}</p></div>}
      <label className="block text-sm font-medium text-slate-700">{step === "enroll" ? "2. Código do aplicativo" : "Código TOTP"}<input className={`${inputClass} text-center font-mono text-lg tracking-[.35em]`} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))} placeholder="000000" /></label>
      {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</p>}
      <button disabled={busy} className="w-full rounded-xl bg-blue-800 px-4 py-3.5 text-sm font-semibold text-white transition hover:bg-blue-900 disabled:cursor-wait disabled:opacity-60">{busy ? "Validando código..." : step === "enroll" ? "Ativar MFA e entrar" : "Verificar e entrar"}</button>
      <button type="button" onClick={async () => { await createClient().auth.signOut(); setStep("credentials"); setError(""); }} className="w-full py-2 text-sm font-medium text-slate-500 hover:text-slate-800">Voltar para o login</button>
    </form>}
  </>;
}
