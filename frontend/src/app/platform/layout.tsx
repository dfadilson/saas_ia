"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";

export default function PlatformLayout({ children }: { children: ReactNode }) {
  const router = useRouter(); const path = usePathname(); const [allowed, setAllowed] = useState(false); const [checking, setChecking] = useState(true);
  useEffect(() => { let active = true; void (async () => { try { const me = await api.me(); const level = await createClient().auth.mfa.getAuthenticatorAssuranceLevel(); if (!me.platform_roles.includes("PLATFORM_OWNER")) { setAllowed(false); return; } if (level.data?.currentLevel !== "aal2") { await createClient().auth.signOut(); router.replace("/login"); return; } if (active) setAllowed(true); } catch { if (active) router.replace("/login"); } finally { if (active) setChecking(false); } })(); return () => { active = false; }; }, [router]);
  if (checking) return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Validando acesso à plataforma…</main>;
  if (!allowed) return <main className="grid min-h-screen place-items-center p-6"><p role="alert" className="rounded-xl bg-amber-50 p-5 text-sm text-amber-900">Acesso exclusivo a PLATFORM_OWNER com MFA AAL2.</p></main>;
  const links = [["/platform/tenants", "Estabelecimentos"], ["/platform/leads", "Leads"], ["/platform/acessos", "Acessos"], ["/platform/ia", "Consumo de IA"], ["/platform/whatsapp", "Proteção do WhatsApp"], ["/platform/suporte", "Suporte"], ["/platform/monitoring", "Monitoramento"]];
  return <div className="min-h-screen bg-[#f6f8fc] text-slate-900 md:flex"><aside className="border-b border-slate-200 bg-white p-5 md:min-h-screen md:w-64 md:border-b-0 md:border-r"><Link href="/platform/tenants" className="text-xl font-bold">Zuxo<span className="text-blue-700">IA</span></Link><p className="mt-1 text-xs text-slate-500">Administração global</p><nav className="mt-8 flex gap-2 overflow-x-auto md:flex-col">{links.map(([href, label]) => <Link key={href} href={href} className={`rounded-lg px-3 py-2.5 text-sm ${path === href ? "bg-blue-50 font-semibold text-blue-800" : "text-slate-600 hover:bg-slate-50"}`}>{label}</Link>)}</nav></aside><main className="min-w-0 flex-1 p-4 sm:p-8">{children}</main></div>;
}
