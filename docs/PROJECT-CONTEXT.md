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

O `PLATFORM_OWNER` cria tenants e provisiona o primeiro `TENANT_ADMIN` com MFA AAL2. O `TENANT_ADMIN` administra membros apenas no tenant próprio e só pode atribuir papéis locais. A marca atual do portal é ZuxoIA; o tom azul ainda é aproximado até haver a referência de cor oficial.

### Domínios, vitrine e administração

A implantação Next.js compartilha um contêiner e separa a apresentação por host: `zuxoia.iadeveloper.cloud` serve a vitrine pública; `cliente.iadeveloper.cloud` (com os aliases transitórios `clientes` e `portal`) serve login e operação do tenant; `app.iadeveloper.cloud` serve a área global de `PLATFORM_OWNER`. O proxy Next filtra rotas por host para navegação; a autorização efetiva continua no FastAPI e no RLS. Em desenvolvimento local os hosts não restringem as rotas.

As chamadas do frontend ao FastAPI passam pelo Route Handler interno `/api-proxy/[...path]`, que encaminha método, caminho, query string, corpo e os cabeçalhos `Authorization`, `Content-Type` e `Accept` para `process.env.INTERNAL_API_URL`, com fallback `http://saas-core_fastapi:8000`. O navegador usa `NEXT_PUBLIC_API_BASE_URL=/api-proxy` e acessa a API somente pela origem do portal; o endereço interno não é embutido no bundle do cliente. Autenticação, RBAC, MFA e RLS continuam sendo aplicados pelo FastAPI e pelo banco, não pelo proxy. O Route Handler lê `INTERNAL_API_URL` em runtime e responde `502` sem vazar detalhes quando o backend interno está indisponível.

A vitrine coleta leads comerciais em `platform_leads` sob RLS, com limite de até cinco envios por IP em 15 minutos. O banco guarda somente um fingerprint HMAC do IP; webhook externo é opcional e não impede a persistência quando indisponível. Dados comerciais devem ter retenção, acesso e aviso de privacidade definidos antes de operação em escala.

O rodapé da vitrine exibe o botão do Instagram somente quando `NEXT_PUBLIC_INSTAGRAM_URL` contém uma URL `https://instagram.com/...` ou `https://www.instagram.com/...`. Por ser variável `NEXT_PUBLIC_*`, o valor é embutido no build: defina-o como build arg no EasyPanel e refaça o deploy para publicar ou trocar o link.

Contas de equipe são provisionadas diretamente no Supabase Auth com login no domínio `@iadeveloper.cloud` e senha inicial entregue fora do sistema. Gerentes e administradores podem gerir papéis locais e redefinir senhas de funcionários do próprio tenant; `TENANT_ADMIN` e usuários de plataforma ficam ocultos/protegidos contra gestão tenant-local. Senhas nunca entram em auditoria ou logs. Os painéis globais de leads e monitoramento exigem `PLATFORM_OWNER` com AAL2.

A exclusão de funcionário (`DELETE /tenants/{tenant_id}/members/{user_id}`) é permitida a `TENANT_ADMIN` e `MANAGER` (e ao `PLATFORM_OWNER` com AAL2), nunca sobre a própria conta, sobre `TENANT_ADMIN` ou sobre usuários de plataforma. Profissional com agendamentos ativos que ainda não terminaram e motorista com entregas em andamento bloqueiam a exclusão (409). O gerente age com o próprio JWT, de modo que a RLS continua como segunda barreira; só o dono da plataforma usa o service client. O registro do profissional é desativado e desvinculado do login, preservando o histórico de agendamentos. A conta de login só é removida do Supabase Auth quando o usuário não tem vínculo com nenhum outro estabelecimento. A operação gera `tenant_member.delete` na auditoria, com identificador, e-mail e papel; as ações antigas do usuário permanecem em `audit_logs` com `actor_user_id` nulo, conforme o trigger append-only.

### Catálogo de serviços e raças

Serviços mantêm preço e duração base em centavos para retrocompatibilidade. `service_variants` permite preço decimal e duração por porte; regras opcionais por raça substituem preço e duração individualmente. O fallback é variante do porte, variante `ALL` e, por fim, valor base. A cotação do backend também determina a duração usada na disponibilidade e no agendamento. O guia `tenant_breeds` é isolado por estabelecimento; nomes, portes e pelagens iniciais são sugestões editáveis, não orientação veterinária. `pets.breed_id` é opcional e a coluna de raça textual existente permanece para compatibilidade.

### Etapa B — identidade visual e experiência do portal

O tema escuro usa base grafite neutra: fundo `#121316`, superfícies/cards `#1A1C20`, superfícies elevadas e campos `#22252B`, bordas `#2C303A`, texto principal `#F3F4F6` e secundário `#9CA3AF`. A barra lateral do portal permanece no azul profundo `#0D254C`/`#091A36`, com destaque ativo em azul `#1D4ED8`/`#2563EB` translúcido e texto claro, tanto no tema claro quanto no escuro.

A tela de login é neutra para qualquer segmento, sem selo restrito a pet shops, e usa o placeholder `usuario@iadeveloper.cloud`. A coluna esquerda apresenta um carrossel de três benefícios: troca automática a cada 6 segundos, pausa enquanto o ponteiro ou o foco permanece sobre o bloco e troca imediata ao clicar em uma das três bolinhas indicadoras.

O item Instagram aparece na navegação principal dos estabelecimentos sem depender de `enabled_modules.instagram`. A flag continua `false` por padrão; a tela do Instagram exibe um aviso "Em breve" sobre a futura integração com o Instagram Direct e as mensagens, sem simular um canal ativo. A aba Faturamento (`/faturamento`, visível a `TENANT_ADMIN` e `MANAGER`) segue o mesmo padrão "Em breve", sem lógica financeira, porque financeiro completo está fora do MVP.

**Conexão do WhatsApp por QR Code (Bloco C).** Em Configurações, `TENANT_ADMIN` (com MFA aal2) e `MANAGER` conectam o número do estabelecimento lendo um QR Code. O backend (`/api/v1/tenants/{tenant_id}/whatsapp/channel`: `GET` status, `POST /connect`, `POST /disconnect`) cria uma instância da Evolution API por tenant, com nome derivado do `tenant_id` no servidor (`zx-<uuid sem hífens>`), nunca vindo do cliente. Cada canal recebe um segredo aleatório próprio, anexado como `?secret=` à URL de webhook; só o hash SHA-256 fica em `whatsapp_channels.webhook_secret_hash`. O webhook aceita esse segredo (ou os headers `x-webhook-secret`/`apikey` dos canais antigos), resolve o `tenant_id` pelo canal e processa `connection.update` para atualizar `connection_status`. Canais antigos (instância fora do padrão `zx-`) nunca são reprovisionados: só geram QR e status. Variável de runtime nova: `EVOLUTION_WEBHOOK_URL` (URL do webhook do backend como a Evolution a enxerga, sem query string; ex.: `http://saas-core_fastapi:8000/api/v1/webhooks/evolution`). Migration: `202612150002_whatsapp_channel_connection.sql` (colunas de status, índice de um canal EVOLUTION_API por tenant, grants de INSERT/UPDATE ao `service_role`).

**Platform owner com acesso total e ciclo de vida de clientes (Bloco E).** Um `PLATFORM_OWNER` com MFA (`aal2`) atua como `TENANT_ADMIN` virtual em todos os tenants ativos: no banco via `is_tenant_member`/`has_tenant_role` (que consultam `is_platform_owner_aal2()`), no backend via `get_tenant_context`. Sem `aal2` não há acesso a dados de tenants. `/me` lista todos os tenants ativos para o owner (com `via_platform: true` quando não há vínculo próprio), o que alimenta o seletor "Espaço de trabalho" do portal. Em Equipe, `TENANT_ADMIN` e `MANAGER` desativam/excluem usuários comuns; linhas de `TENANT_ADMIN` só aparecem e só podem ser desativadas/excluídas por outro `TENANT_ADMIN` (com MFA) ou pelo platform owner (nunca por `MANAGER`), pelo service client após as validações de `tenant_id`, papel e MFA (a RLS de `tenant_memberships` segue ocultando administradores). Ninguém altera ou exclui a própria conta, o papel de um administrador só muda pelo platform owner, e o último administrador ativo do tenant e as contas da plataforma continuam protegidos. Em `app.iadeveloper.cloud/platform/tenants`: `PATCH /platform/tenants/{id}` desativa/reativa (reversível; o webhook do WhatsApp ignora tenants inativos) e `DELETE /platform/tenants/{id}?confirm_slug=` só exclui tenant já inativo, com o slug digitado, exigindo `aal2`. A exclusão roda a RPC `delete_tenant_for_platform_owner` (cascata completa), mantém `audit_logs` (a FK para `tenants` foi removida de propósito), tenta remover a instância Evolution gerenciada (`zx-…`; instâncias legadas não são tocadas) e apaga contas do Supabase Auth sem outro vínculo. Irreversível. Migration: `202612150003_platform_owner_tenant_access_and_lifecycle.sql`; teste SQL: `supabase/tests/platform_owner_access_test.sql`.

O Guia de raças usa uma lista com uma raça por linha, com Porte, Pelagem, Observações, Preço (R$) editável e botão Salvar por linha. O preço sugerido usa a variante ativa do porte da raça, a variante `ALL` ou o valor base do serviço selecionado; ao salvar, ele é persistido em `breed_service_rules.custom_price` para o serviço escolhido. As Observações continuam em `tenant_breeds.notes`. Ajustes já existentes de duração e observação para a IA (`custom_duration_minutes` e `notes_for_ai`) são preservados ao salvar o preço, e o backend expõe consulta e remoção tenant-scoped dessas regras. O agente WhatsApp continua lendo o preço pela mesma precedência de regra de raça.

No WhatsApp, a conversa aberta é refletida no parâmetro `?chat=<id>`. No mobile, o botão "← Conversas" limpa o parâmetro e volta à lista; o voltar do navegador também retorna à lista e mantém a conversa desselecionada. A lista não seleciona mais a primeira conversa automaticamente.

O script `supabase/tests/rls_isolation_test.sql` acompanha os defaults modulares atuais (`pets`, `pickup_delivery` e `instagram`) e promove o segundo membro a `TENANT_ADMIN` antes de rebaixar o primeiro, sem acionar prematuramente a trava de último administrador ativo.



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
