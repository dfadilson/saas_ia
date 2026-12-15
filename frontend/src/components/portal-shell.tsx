"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Me, type TenantMembership } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";
import { PortalContext } from "./portal-context";

type Props = { children: React.ReactNode };
type NavItem = { href: string; label: string; symbol: string; roles: string[]; module?: string };
const navItems: NavItem[] = [
  { href: "/dashboard", label: "Visão geral", symbol: "◫", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"] },
  { href: "/agenda", label: "Agenda", symbol: "▦", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"] },
  { href: "/clientes", label: "Clientes e pets", symbol: "♧", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"] },
  { href: "/whatsapp", label: "WhatsApp", symbol: "◉", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"] },
  { href: "/instagram", label: "Instagram", symbol: "◎", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"], module: "instagram" },
  { href: "/leva-e-traz", label: "Leva e traz", symbol: "↗", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "DRIVER"], module: "pickup_delivery" },
  { href: "/servicos", label: "Serviços", symbol: "✳", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"] },
  { href: "/racas", label: "Guia de raças", symbol: "♧", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"], module: "pets" },
  { href: "/conhecimento", label: "Conhecimento IA", symbol: "◇", roles: ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"] },
  { href: "/configuracoes", label: "Configurações", symbol: "⚙", roles: ["TENANT_ADMIN", "MANAGER"] },
  { href: "/equipe", label: "Equipe", symbol: "♙", roles: ["TENANT_ADMIN"] },
];

export function PortalShell({ children }: Props) {
  const pathname = usePathname();
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [tenant, setTenant] = useState<TenantMembership | null>(null);
  const [userEmail, setUserEmail] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [permissionMessage, setPermissionMessage] = useState("");
  const [darkMode, setDarkMode] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const client = createClient();
      const [{ data: sessionData }, profile] = await Promise.all([client.auth.getSession(), api.me()]);
      setMe(profile);
      setUserEmail(sessionData.session?.user.email ?? "");
      const savedTenant = window.localStorage.getItem("portal.tenant_id");
      const active = profile.tenant_memberships.find((item) => item.tenant_id === savedTenant) ?? profile.tenant_memberships[0] ?? null;
      setTenant(active);
      if (active) window.localStorage.setItem("portal.tenant_id", active.tenant_id);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Não foi possível carregar seu espaço de trabalho.");
    } finally {
      setLoading(false);
    }
  }, []);

  // Resolve the authenticated profile after mount; refresh writes state after network calls.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const handleForbidden = (event: Event) => setPermissionMessage((event as CustomEvent<string>).detail);
    window.addEventListener("portal:forbidden", handleForbidden);
    return () => window.removeEventListener("portal:forbidden", handleForbidden);
  }, []);
  useEffect(() => {
    const dark = window.localStorage.getItem("zuxoia.theme") === "dark";
    document.documentElement.classList.toggle("dark", dark);
    setDarkMode(dark);
  }, []);

  const visibleItems = useMemo(() => navItems.filter((item) => {
    if (["/racas", "/leva-e-traz"].includes(item.href) && tenant?.vertical_type !== "PETSHOP") return false;
    if (item.module && tenant?.enabled_modules[item.module] !== true) return false;
    if (item.href === "/dashboard") return true;
    return Boolean(tenant && item.roles.includes(tenant.role));
  }), [tenant]);

  async function signOut() {
    await createClient().auth.signOut();
    window.localStorage.removeItem("portal.tenant_id");
    router.replace("/login");
    router.refresh();
  }

  function changeTenant(tenantId: string) {
    const selected = me?.tenant_memberships.find((item) => item.tenant_id === tenantId) ?? null;
    setTenant(selected);
    if (selected) window.localStorage.setItem("portal.tenant_id", selected.tenant_id);
    setPermissionMessage("");
  }

  function toggleTheme() {
    const next = !darkMode;
    setDarkMode(next);
    document.documentElement.classList.toggle("dark", next);
    window.localStorage.setItem("zuxoia.theme", next ? "dark" : "light");
  }

  const initials = (userEmail.split("@")[0] || "U").slice(0, 2).toUpperCase();

  return (
    <PortalContext.Provider value={{ me, tenant, userEmail, refresh }}>
      <div className="min-h-screen bg-[#f6f8fc] text-slate-900">
        {mobileOpen && <button aria-label="Fechar menu" className="fixed inset-0 z-30 bg-slate-950/35 lg:hidden" onClick={() => setMobileOpen(false)} />}
        <aside className={`fixed inset-y-0 left-0 z-40 flex w-[264px] flex-col border-r border-slate-200 bg-white transition-transform lg:translate-x-0 ${mobileOpen ? "translate-x-0" : "-translate-x-full"}`}>
          <div className="flex h-[76px] items-center gap-3 border-b border-slate-100 px-6">
            <div className="grid size-10 place-items-center rounded-xl bg-blue-700 text-xl font-bold text-white">Z</div>
            <p className="text-base font-bold tracking-tight">Zuxo<span className="text-blue-700">IA</span></p>
          </div>
          <div className="px-4 pt-6">
            <p className="mb-3 px-3 text-[10px] font-bold uppercase tracking-[.17em] text-slate-400">Espaço de trabalho</p>
            {me && me.tenant_memberships.length > 0 ? (
              <select aria-label="Selecionar estabelecimento" className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-sm font-semibold outline-none focus:border-blue-600" value={tenant?.tenant_id ?? ""} onChange={(event) => changeTenant(event.target.value)}>
                {me.tenant_memberships.map((item) => <option key={item.tenant_id} value={item.tenant_id}>{item.tenant_name}</option>)}
              </select>
            ) : <div className="rounded-xl bg-slate-50 p-3 text-xs text-slate-500">Nenhum estabelecimento vinculado.</div>}
          </div>
          <nav aria-label="Navegação principal" className="mt-7 flex-1 space-y-1 px-3">
            <p className="mb-3 px-3 text-[10px] font-bold uppercase tracking-[.17em] text-slate-400">Menu principal</p>
            {visibleItems.map((item) => {
              const active = pathname === item.href || (item.href !== "/dashboard" && pathname.startsWith(`${item.href}/`));
              return <Link key={item.href} href={item.href} onClick={() => setMobileOpen(false)} className={`flex items-center gap-3 rounded-xl px-3 py-3 text-[13px] font-medium transition ${active ? "bg-blue-50 text-blue-800" : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"}`}>
                <span className={`grid size-7 place-items-center rounded-lg text-base ${active ? "bg-blue-100" : "text-slate-400"}`}>{item.symbol}</span>{item.href === "/clientes" && (tenant?.vertical_type !== "PETSHOP" || tenant.enabled_modules.pets !== true) ? "Clientes" : item.label}
                {item.href === "/whatsapp" && <span className="ml-auto size-2 rounded-full bg-amber-400" title="Conversas podem precisar de atenção" />}
              </Link>;
            })}
            {me?.platform_roles.includes("PLATFORM_OWNER") && <Link href="/platform/tenants" className="mt-4 flex items-center gap-3 rounded-xl border border-blue-100 bg-blue-50 px-3 py-3 text-[13px] font-semibold text-blue-800"><span className="grid size-7 place-items-center rounded-lg bg-blue-100">⌘</span>Admin da plataforma</Link>}
          </nav>
          <div className="m-4 rounded-2xl bg-[#f3f7f4] p-4">
            <p className="text-xs font-semibold text-slate-800">ZuxoIA</p>
            <p className="mt-1 text-[11px] leading-5 text-slate-500">Agenda, clientes e conversas em um só lugar.</p>
          </div>
          <div className="border-t border-slate-100 p-4">
            <button onClick={() => void signOut()} className="flex w-full items-center gap-3 rounded-xl p-2 text-left hover:bg-slate-50">
              <span className="grid size-9 place-items-center rounded-full bg-blue-100 text-xs font-bold text-blue-800">{initials}</span>
              <span className="min-w-0 flex-1"><span className="block truncate text-xs font-semibold">{userEmail || "Conta autenticada"}</span><span className="block text-[11px] text-slate-500">{tenant?.role?.replaceAll("_", " ") ?? "Portal"}</span></span>
              <span className="text-slate-400">↪</span>
            </button>
          </div>
        </aside>

        <div className="min-h-screen lg:pl-[264px]">
          <header className="sticky top-0 z-20 flex h-[76px] items-center justify-between border-b border-slate-200/80 bg-white/90 px-4 backdrop-blur-md sm:px-8">
            <div className="flex items-center gap-3"><button aria-label="Abrir menu" onClick={() => setMobileOpen(true)} className="grid size-10 place-items-center rounded-xl border border-slate-200 text-lg lg:hidden">☰</button><div><p className="text-sm font-semibold">{tenant?.tenant_name ?? "Portal do estabelecimento"}</p><p className="text-[11px] text-slate-500">{tenant?.vertical_type === "PETSHOP" ? "Pet shop" : tenant?.vertical_type ?? "Painel operacional"}</p></div></div>
            <div className="flex items-center gap-3"><span className="hidden items-center gap-2 rounded-full bg-blue-50 px-3 py-2 text-[11px] font-medium text-blue-800 sm:flex"><span className="size-1.5 rounded-full bg-blue-500" /> Sistema conectado</span><button onClick={toggleTheme} aria-label={darkMode ? "Ativar tema claro" : "Ativar tema escuro"} title={darkMode ? "Tema claro" : "Tema escuro"} className="grid size-9 place-items-center rounded-xl border border-slate-200 text-sm text-slate-600">{darkMode ? "☀" : "☾"}</button><span className="grid size-9 place-items-center rounded-full bg-[#f1f4f2] text-xs font-bold text-slate-700">{initials}</span></div>
          </header>
          <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-8 sm:py-8">
            {permissionMessage && <div role="alert" className="mb-5 flex items-start justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"><span>{permissionMessage}</span><button onClick={() => setPermissionMessage("")} aria-label="Fechar aviso">×</button></div>}
            {loading ? <div className="grid min-h-[45vh] place-items-center"><div className="text-center"><span className="mx-auto block size-8 animate-spin rounded-full border-2 border-blue-700 border-r-transparent" /><p className="mt-3 text-sm text-slate-500">Carregando seu espaço...</p></div></div> : error ? <div role="alert" className="rounded-2xl border border-rose-200 bg-white p-6"><p className="font-semibold text-rose-800">Não foi possível carregar o portal</p><p className="mt-2 text-sm text-slate-600">{error}</p><button onClick={() => { setLoading(true); void refresh(); }} className="mt-4 rounded-lg bg-slate-900 px-4 py-2 text-sm text-white">Tentar novamente</button></div> : tenant ? <div key={tenant.tenant_id}>{children}</div> : <div className="rounded-2xl border border-slate-200 bg-white p-8"><h1 className="text-lg font-semibold">Nenhum estabelecimento disponível</h1><p className="mt-2 text-sm text-slate-600">Sua conta não possui um vínculo ativo com um estabelecimento. Peça ao administrador para revisar seu acesso.</p>{me?.platform_roles.includes("PLATFORM_OWNER") && <Link className="mt-4 inline-block font-semibold text-blue-700" href="/platform/tenants">Abrir administração da plataforma →</Link>}</div>}
          </main>
        </div>
      </div>
    </PortalContext.Provider>
  );
}
