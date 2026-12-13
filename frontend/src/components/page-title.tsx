export function PageTitle({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description?: string; action?: React.ReactNode }) {
  return <div className="mb-7 flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div>{eyebrow && <p className="mb-2 text-[10px] font-bold uppercase tracking-[.17em] text-emerald-700">{eyebrow}</p>}<h1 className="text-2xl font-semibold tracking-tight text-slate-900 sm:text-[28px]">{title}</h1>{description && <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">{description}</p>}</div>{action}</div>;
}

export function Panel({ title, subtitle, action, children, className = "" }: { title: string; subtitle?: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return <section className={`rounded-2xl border border-slate-200/80 bg-white p-5 shadow-[0_2px_8px_rgba(15,23,42,.025)] sm:p-6 ${className}`}><div className="mb-5 flex items-start justify-between gap-4"><div><h2 className="text-sm font-semibold text-slate-900">{title}</h2>{subtitle && <p className="mt-1 text-xs text-slate-500">{subtitle}</p>}</div>{action}</div>{children}</section>;
}

export function StatusPill({ value }: { value: string }) {
  const config: Record<string, string> = {
    PENDING_CONFIRMATION: "bg-amber-50 text-amber-800",
    CONFIRMED: "bg-emerald-50 text-emerald-800",
    IN_PROGRESS: "bg-sky-50 text-sky-800",
    COMPLETED: "bg-slate-100 text-slate-600",
    CANCELED: "bg-rose-50 text-rose-700",
    NO_SHOW: "bg-rose-50 text-rose-700",
    AI_ACTIVE: "bg-emerald-50 text-emerald-800",
    HUMAN_HANDOFF: "bg-amber-50 text-amber-800",
    DRAFT: "bg-amber-50 text-amber-800",
    APPROVED: "bg-emerald-50 text-emerald-800",
  };
  const label: Record<string, string> = { PENDING_CONFIRMATION: "Aguardando confirmação", CONFIRMED: "Confirmado", IN_PROGRESS: "Em andamento", COMPLETED: "Concluído", CANCELED: "Cancelado", NO_SHOW: "Não compareceu", AI_ACTIVE: "IA ativa", HUMAN_HANDOFF: "Atendimento humano", DRAFT: "Rascunho", APPROVED: "Aprovado" };
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-[10px] font-semibold ${config[value] ?? "bg-slate-100 text-slate-600"}`}>{label[value] ?? value.replaceAll("_", " ")}</span>;
}

export function InlineError({ message }: { message: string }) {
  return <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{message}</div>;
}

export function LoadingRows({ label = "Carregando informações..." }: { label?: string }) {
  return <div className="flex items-center gap-3 py-8 text-sm text-slate-500"><span className="size-5 animate-spin rounded-full border-2 border-emerald-700 border-r-transparent" />{label}</div>;
}
