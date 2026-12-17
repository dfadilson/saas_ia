import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { LoginForm } from "@/components/login-form";
import { LoginShowcase } from "@/components/login-showcase";
import { SiteVisitTracker } from "@/components/site-visit-tracker";

export const metadata: Metadata = { title: "Entrar" };

export default async function LoginPage() {
  // Someone who already has a fully verified (MFA) session does not need to sign in again.
  const { data } = await (await createClient()).auth.getClaims();
  if (data?.claims?.sub && data.claims.aal === "aal2") {
    const requested = (await headers()).get("x-forwarded-host") ?? (await headers()).get("host") ?? "";
    const host = requested.split(",")[0].trim().toLowerCase().replace(/:\d+$/, "");
    redirect(host === "app.iadeveloper.cloud" ? "/platform/tenants" : "/dashboard");
  }
  return <main className="grid min-h-screen bg-white lg:grid-cols-[1fr_1fr]">
    <SiteVisitTracker />
    <section className="login-showcase-panel relative hidden overflow-hidden p-12 text-white lg:flex lg:flex-col lg:justify-between">
      <div className="absolute -right-20 -top-28 size-[420px] rounded-full border border-white/10" /><div className="absolute -right-2 -top-10 size-[280px] rounded-full border border-white/10" /><div className="absolute -bottom-40 -left-24 size-[460px] rounded-full bg-blue-400/10 blur-3xl" />
      <div className="relative flex items-center gap-3"><span className="grid size-11 place-items-center rounded-2xl bg-[#f8fafc] text-xl font-bold text-[#0d254c]">Z</span><span className="text-lg font-bold">Zuxo<span className="text-blue-300">IA</span></span></div>
      <LoginShowcase />
      <p className="relative text-xs text-blue-100/60">Um espaço de trabalho mais simples para sua equipe.</p>
    </section>
    <section className="flex min-h-screen items-center justify-center px-5 py-12 sm:px-10"><div className="w-full max-w-[420px]"><div className="mb-10 flex items-center gap-3 lg:hidden"><span className="grid size-10 place-items-center rounded-xl bg-blue-700 text-xl font-bold text-white">Z</span><span className="font-bold">Zuxo<span className="text-blue-700">IA</span></span></div><LoginForm /></div></section>
  </main>;
}
