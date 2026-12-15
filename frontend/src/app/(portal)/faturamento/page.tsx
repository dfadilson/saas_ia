import { PageTitle, Panel } from "@/components/page-title";

export default function BillingComingSoonPage() {
  return <>
    <PageTitle eyebrow="Financeiro" title="Faturamento" description="Esta área vai ficar no mesmo lugar onde sua equipe já organiza o dia a dia do estabelecimento." />
    <Panel title="Em breve" subtitle="Estamos preparando a área de faturamento.">
      <div className="grid min-h-64 place-items-center rounded-2xl border border-blue-100 bg-blue-50/60 p-8 text-center">
        <div className="max-w-lg">
          <span className="mx-auto inline-flex items-center rounded-full border border-blue-200 bg-white px-3 py-1 text-[11px] font-bold uppercase tracking-[.16em] text-blue-800">Em breve</span>
          <span className="mx-auto mt-5 grid size-16 place-items-center rounded-2xl bg-blue-100 text-3xl text-blue-800">¤</span>
          <p className="mt-4 text-base font-semibold text-slate-900">O faturamento está chegando à ZuxoIA</p>
          <p className="mt-2 text-sm leading-6 text-slate-600">Em breve você poderá acompanhar o faturamento por aqui, com a mesma organização do restante do portal.</p>
          <p className="mt-4 text-xs text-slate-500">Enquanto isso, a agenda e o atendimento continuam funcionando normalmente.</p>
        </div>
      </div>
    </Panel>
  </>;
}
