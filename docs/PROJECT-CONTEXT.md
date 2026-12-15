PROJECT CONTEXT — SaaS IA PARA PET SHOPS E BARBEARIAS



1\. Visão do produto



Desenvolver um SaaS multi-tenant para pequenos estabelecimentos, começando por Pet Shops e Barbearias, com atendimento automatizado por IA.



A plataforma deverá organizar processos operacionais e automatizar o atendimento via WhatsApp, respeitando as regras específicas de cada estabelecimento.



O produto deve priorizar simplicidade, confiabilidade, segurança e viabilidade comercial.



2\. Problemas que o produto resolve



\* Organização de agendamentos.

\* Atendimento automatizado via WhatsApp.

\* Consulta de serviços, preços e disponibilidade.

\* Conhecimento das regras específicas de cada pet shop.

\* Transferência para atendimento humano.

\* Organização básica do serviço de leva e traz.



3\. Stack tecnológica definida



\* Frontend: Next.js.

\* Backend: FastAPI / Python.

\* Banco de dados: PostgreSQL via Supabase Cloud.

\* Autenticação: Supabase Auth.

\* Automação: n8n.

\* WhatsApp inicial: Evolution API, sujeita à validação.

\* Inteligência artificial: Gemini API.

\* Infraestrutura: Linux KVM com Docker.



4\. Arquitetura



\* Aplicação compartilhada.

\* Banco compartilhado.

\* Isolamento lógico por tenant\_id.

\* RLS no PostgreSQL.

\* Backend como responsável pelas regras de negócio.

\* Banco de dados como fonte oficial das informações.

\* n8n utilizado para automações assíncronas.

\* Integrações desacopladas por adaptadores.

### Modelo modular por estabelecimento

O produto compartilha um core de atendimento e agenda. Cada estabelecimento tem `vertical_type` (`PETSHOP` ou `BARBEARIA`) e `enabled_modules`; a primeira expansão suportada inclui Pet Shop e Barbearia, sem presumir que outras verticais estejam implementadas. O backend valida a vertical e os módulos em cada operação. `pet_id` é exigido somente quando a vertical é `PETSHOP` e o módulo `pets` está ativo. Barbearias não recebem menus de raças nem leva e traz.

### Agenda e capacidade

Os horários semanais são armazenados por tenant e interpretados no fuso horário local do estabelecimento. A disponibilidade considera a duração cotada para porte e raça e agendamentos em estados ativos. Reservas atribuídas a profissionais não podem se sobrepor, regra protegida no PostgreSQL. Profissionais veem e atualizam somente seus próprios agendamentos; reservas sem profissional usam `tenants.max_concurrent_appointments`. Estados cancelados e `NO_SHOW` liberam a capacidade. Agendamentos feitos diretamente no portal são confirmados; no WhatsApp, a IA só efetiva depois da confirmação explícita do cliente.

O leva e traz permanece um registro de transporte separado da agenda profissional. A retirada é planejada 20 minutos antes do início do atendimento e a entrega 20 minutos após o término; esses eventos não ocupam a capacidade dos profissionais.

O `PLATFORM_OWNER` cria tenants e convida o primeiro `TENANT_ADMIN` com MFA AAL2. O `TENANT_ADMIN` administra membros apenas no tenant próprio e só pode atribuir papéis locais. A marca atual do portal é ZuxoIA; o tom azul ainda é aproximado até haver a referência de cor oficial.

### Catálogo de serviços e raças

Serviços mantêm preço e duração base em centavos para retrocompatibilidade. `service_variants` permite preço decimal e duração por porte; regras opcionais por raça substituem preço e duração individualmente. O fallback é variante do porte, variante `ALL` e, por fim, valor base. A cotação do backend também determina a duração usada na disponibilidade e no agendamento. O guia `tenant_breeds` é isolado por estabelecimento; nomes, portes e pelagens iniciais são sugestões editáveis, não orientação veterinária. `pets.breed_id` é opcional e a coluna de raça textual existente permanece para compatibilidade.



5\. Módulos do MVP



1\. Gestão de estabelecimentos.

2\. Usuários e permissões.

3\. Clientes e pets.

4\. Serviços e produtos básicos.

5\. Profissionais.

6\. Agenda.

7\. Base de conhecimento da IA.

8\. Atendimento WhatsApp.

9\. Transferência para atendimento humano.

10\. Leva e traz básico.



6\. Inteligência artificial



A IA deverá utilizar informações estruturadas e uma base de conhecimento específica de cada estabelecimento.



Não utilizar fine-tuning individual por pet shop no MVP.



A IA não será a fonte oficial dos dados.



Não poderá inventar preços, horários, disponibilidade ou políticas.



Operações que alterem informações deverão passar pelo backend e respeitar permissões e regras de negócio.



7\. Segurança e identidade



Modelo RBAC + ABAC.



Papéis da plataforma:



\* PLATFORM\_OWNER

\* PLATFORM\_SUPPORT

\* PLATFORM\_AGENT



Papéis dos estabelecimentos:



\* TENANT\_ADMIN

\* MANAGER

\* RECEPTIONIST

\* PROFESSIONAL

\* DRIVER



MFA obrigatório para Master Admin e Tenant Admin, utilizando TOTP inicialmente.



Implementar RLS, auditoria, privilégio mínimo, isolamento entre tenants e validação de permissões no backend.



8\. AI Operations Copilot



Agente interno destinado ao monitoramento e diagnóstico da infraestrutura e automações.



Iniciar exclusivamente em READ\_ONLY.



Não poderá executar comandos, modificar workflows, reiniciar serviços ou alterar dados.



Deverá ser independente do atendimento aos clientes.



9\. Funcionalidades fora do MVP



Não desenvolver inicialmente:



\* ERP completo.

\* Financeiro completo.

\* Controle fiscal.

\* Estoque avançado.

\* Otimização de rotas.

\* Aplicativo móvel nativo.

\* Fine-tuning individual.

\* Microsserviços sem necessidade comprovada.

\* Marketplace de agentes.

\* Autonomia administrativa da IA.



10\. Princípios técnicos



\* Segurança desde a fundação.

\* Isolamento rigoroso entre clientes.

\* Backend como autoridade sobre operações.

\* IA com permissões limitadas.

\* n8n não será o sistema principal.

\* Credenciais protegidas e nunca expostas no frontend.

\* Testes automatizados desde o início.

\* Dados sintéticos durante o desenvolvimento.



11\. Decisões pendentes



\* Nome definitivo do produto.

\* Domínio definitivo.

\* Provedor de infraestrutura.

\* Situação da antiga VM.

\* Validação da Evolution API.

\* Estratégia de cobrança.

\* Planos comerciais.

\* Primeiros estabelecimentos-piloto.

\* Estratégia de backup e recuperação.

\* Custos operacionais.



Não considerar essas decisões como definidas.



12\. Objetivo do desenvolvimento



Construir primeiro uma fundação técnica segura e funcional.



Validar o produto com estabelecimentos reais antes de ampliar funcionalidades.



Evitar overengineering e priorizar problemas reais dos clientes.



\## Infraestrutura e hospedagem



\- Provedor da VPS: ainda não definido.

\- Prioridade: baixo custo com desempenho adequado.

\- Sistema operacional: Ubuntu Server LTS.

\- Gerenciamento: EasyPanel.

\- Containers: Docker.

\- DNS: Cloudflare Free.

\- Banco: Supabase Cloud.

\- Infraestrutura versionada no Git.

\- Backups externos obrigatórios.

\- Painéis administrativos protegidos.

\- Não misturar gerenciamento manual e gerenciamento pelo EasyPanel sem estratégia definida.

