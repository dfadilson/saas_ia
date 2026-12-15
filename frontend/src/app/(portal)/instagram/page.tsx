import { PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

export default function InstagramComingSoonPage() {
  const { tenant } = usePortal();
  if (!tenant?.enabled_modules.instagram) return <><PageTitle eyebrow="Canal de atendimento" title="Instagram" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">Este módulo não está habilitado para o estabelecimento.</p></Panel></>;
  return <>
    <PageTitle eyebrow="Canal de atendimento" title="Instagram" description="A conexão do Instagram será disponibilizada em uma próxima etapa." />
    <Panel title="Em breve" subtitle="Seu atendimento por WhatsApp continua disponível normalmente.">
      <div className="grid min-h-64 place-items-center rounded-xl bg-slate-50 p-8 text-center">
        <div><span className="mx-auto grid size-14 place-items-center rounded-2xl bg-blue-100 text-2xl text-blue-800">◎</span><p className="mt-4 text-base font-semibold text-slate-900">Instagram está no nosso planejamento</p><p className="mt-2 max-w-md text-sm leading-6 text-slate-500">A integração só será ativada depois que os fluxos de permissão e conexão estiverem prontos.</p></div>
      </div>
    </Panel>
  </>;
}
