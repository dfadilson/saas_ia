const benefits = [
  ["Atendimento 24h no WhatsApp", "A IA responde seus clientes, tira dúvidas sobre serviços e valores e propõe horários a qualquer hora, inclusive fora do expediente."],
  ["Agenda que respeita o seu negócio", "Considera horário de funcionamento, equipe e duração de cada serviço, para que ninguém marque um horário que não existe."],
  ["Você no controle", "A IA só confirma um agendamento depois do “sim” escrito do cliente, e sua equipe pode assumir a conversa quando quiser."],
  ["Leva e traz organizado", "Se você busca ou entrega no endereço do cliente, a ZuxoIA controla motoristas e a capacidade de cada dia, e a IA já lembra o endereço cadastrado."],
  ["Clientes que voltam", "Acompanha clientes que não usam seus serviços há 30 dias ou mais e os convida a voltar, sem você precisar lembrar de cada um."],
  ["Dados separados e seguros", "Cada estabelecimento tem o seu espaço, isolado dos demais, com acesso por perfis para administrador, recepção e equipe."],
] as const;

const faq = [
  ["O que a ZuxoIA pode fazer por você?", "Atende seus clientes no WhatsApp, informa os serviços e valores que você cadastrou, consulta a agenda e marca horários. Quando o assunto precisa de uma pessoa, avisa sua equipe. Tudo fica organizado no mesmo painel: clientes, agenda e equipe."],
  ["Preciso trocar meu número de WhatsApp?", "Não. Você conecta o WhatsApp do seu negócio lendo um QR Code, e continua usando o mesmo número."],
  ["A IA marca horários sem eu saber?", "Não. A IA só confirma um agendamento depois que o cliente responde “sim” por escrito, e todo agendamento aparece na sua agenda."],
  ["E se o cliente quiser falar com uma pessoa?", "Sua equipe pode assumir a conversa a qualquer momento, e a IA também transfere o atendimento quando o assunto exige uma pessoa."],
  ["Os dados do meu negócio ficam seguros?", "Os dados de cada estabelecimento ficam separados dos demais, e o acesso ao painel é feito por perfis de usuário, cada um com as permissões que precisa."],
  ["Como começo e quanto custa?", "Os 5 primeiros clientes ganham 2 meses grátis. Clique em “Quero ser cliente”, conte um pouco sobre o seu negócio e nossa equipe fala com você."],
] as const;

export function VitrineBenefits() {
  return (
    <section aria-labelledby="benefits-title" className="mx-auto max-w-7xl px-5 pb-20">
      <div className="text-center">
        <p className="text-xs font-bold uppercase tracking-[.2em] text-blue-700">Vantagens</p>
        <h2 id="benefits-title" className="mt-3 text-3xl font-semibold tracking-tight">Por que escolher a ZuxoIA?</h2>
      </div>
      <ul className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {benefits.map(([title, text]) => (
          <li key={title} className="rounded-2xl border border-slate-100 bg-slate-50 p-6">
            <h3 className="text-lg font-semibold">{title}</h3>
            <p className="mt-2 text-sm leading-6 text-slate-600">{text}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function VitrineFaq() {
  return (
    <section aria-labelledby="faq-title" className="mx-auto max-w-3xl px-5 pb-20">
      <div className="text-center">
        <p className="text-xs font-bold uppercase tracking-[.2em] text-blue-700">Dúvidas</p>
        <h2 id="faq-title" className="mt-3 text-3xl font-semibold tracking-tight">Perguntas frequentes</h2>
      </div>
      <div className="mt-8 space-y-3">
        {faq.map(([question, answer]) => (
          <details key={question} className="group rounded-2xl border border-slate-200 bg-white px-5 py-4">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-base font-semibold">
              {question}
              <span aria-hidden="true" className="text-xl text-blue-700 transition group-open:rotate-45">+</span>
            </summary>
            <p className="mt-3 text-sm leading-6 text-slate-600">{answer}</p>
          </details>
        ))}
      </div>
    </section>
  );
}
