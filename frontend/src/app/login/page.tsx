import type { Metadata } from "next";
import { LoginForm } from "@/components/login-form";

export const metadata: Metadata = { title: "Entrar" };

export default function LoginPage() {
  return <main className="grid min-h-screen bg-white lg:grid-cols-[1fr_1fr]">
    <section className="relative hidden overflow-hidden bg-[#102a56] p-12 text-white lg:flex lg:flex-col lg:justify-between">
      <div className="absolute -right-20 -top-28 size-[420px] rounded-full border border-white/10" /><div className="absolute -right-2 -top-10 size-[280px] rounded-full border border-white/10" /><div className="absolute -bottom-40 -left-24 size-[460px] rounded-full bg-blue-400/10 blur-3xl" />
      <div className="relative flex items-center gap-3"><span className="grid size-11 place-items-center rounded-2xl bg-white text-xl font-bold text-blue-800">Z</span><span className="text-lg font-bold">Zuxo<span className="text-blue-300">IA</span></span></div>
      <div className="relative max-w-lg"><span className="rounded-full border border-white/20 px-3 py-1.5 text-xs text-blue-100">GESTÃO PARA PET SHOPS</span><h1 className="mt-6 text-5xl font-semibold leading-[1.12] tracking-tight">Mais tempo para cuidar do que importa.</h1><p className="mt-5 max-w-md text-base leading-7 text-blue-100/75">Organize a agenda, acompanhe os clientes e mantenha cada conversa em boas mãos.</p><div className="mt-10 flex gap-2"><span className="size-2 rounded-full bg-blue-300" /><span className="size-2 rounded-full bg-white/30" /><span className="size-2 rounded-full bg-white/30" /></div></div>
      <p className="relative text-xs text-blue-100/60">Um espaço de trabalho mais simples para sua equipe.</p>
    </section>
    <section className="flex min-h-screen items-center justify-center px-5 py-12 sm:px-10"><div className="w-full max-w-[420px]"><div className="mb-10 flex items-center gap-3 lg:hidden"><span className="grid size-10 place-items-center rounded-xl bg-blue-700 text-xl font-bold text-white">Z</span><span className="font-bold">Zuxo<span className="text-blue-700">IA</span></span></div><LoginForm /></div></section>
  </main>;
}
