# Arquitetura de Segurança

## Princípios

- **Deny by Default:** negar qualquer acesso que não esteja explicitamente autorizado.
- **Least Privilege:** conceder somente ações e dados necessários à tarefa e ao papel.
- **Defense in Depth:** validar identidade e autorização no backend, aplicar RLS no PostgreSQL e manter integridade relacional no banco.
- O backend é autoridade para regras de negócio; a IA e o n8n não substituem autorização nem fonte oficial de dados.

## Autenticação, sessão e MFA

- Supabase Auth autentica usuários. FastAPI valida tokens e verifica assinatura, emissor, audiência, validade e identidade antes de autorizar uma requisição.
- O tenant e o papel efetivos são obtidos de `tenant_memberships`, não aceitos diretamente de headers ou payloads do frontend.
- TOTP é o método inicial de MFA para `PLATFORM_OWNER` e `TENANT_ADMIN`. Rotas sensíveis exigem que o backend verifique o nível `aal2` do token Supabase validado. A interface não é a barreira de segurança.
- As políticas RLS de escrita do catálogo também conferem `aal2` para `TENANT_ADMIN`, reduzindo o risco de contorno da dependência FastAPI por acesso direto ao PostgREST.
- Fluxos de recuperação e troca do segundo fator devem preservar a exigência de MFA e produzir auditoria; detalhes operacionais precisam ser definidos antes da ativação em produção.
- Chaves privilegiadas do Supabase permanecem somente em serviços backend confiáveis e nunca são enviadas ao navegador.

## Autorização e banco de dados

- Implementar RBAC com ABAC limitado aos atributos de vínculo definidos na matriz IAM.
- Validar tenant, papel, atributos e propriedade do recurso no FastAPI em toda operação.
- RLS é obrigatória nas tabelas multi-tenant, habilitada e forçada. A identidade de usuário deve ser preservada nas consultas normais para que políticas baseadas no JWT possam operar.
- `service_role` pode ignorar RLS; mantê-lo restrito a exceções sistêmicas documentadas, com filtro explícito de tenant, validação de IDs e auditoria. Não considerar `FORCE ROW LEVEL SECURITY` proteção contra `BYPASSRLS`.
- Usar chaves estrangeiras compostas com `tenant_id` para relações entre entidades de tenant e restrições no banco para invariantes de integridade.
- Criação e alterações de membros são sempre escopadas por `tenant_id`; o backend aceita papéis locais, exige AAL2 para operações administrativas de `TENANT_ADMIN` e o banco protege a existência de ao menos um `TENANT_ADMIN` ativo.
- Agendamentos de profissional têm ABAC no backend e RLS no banco; o perfil só pode atualizar o status nas transições operacionais permitidas.
- Segredos de banco e de provedores não podem entrar no Git, frontend, mensagens de erro ou logs.
- A separação de host (`zuxoia.iadeveloper.cloud`, `cliente.iadeveloper.cloud` e `app.iadeveloper.cloud`) é defesa de navegação, nunca autorização: o backend valida papel e MFA em toda rota privilegiada. Os aliases `clientes` e `portal` permanecem apenas para transição.
- Produção desativa `/docs`, `/redoc` e `/openapi.json`; a publicação deliberada requer `ENABLE_API_DOCS=true`. CORS usa somente os três hosts oficiais em produção; origens locais ficam restritas a desenvolvimento.
- A captação pública aplica rate limit persistido e armazena fingerprint HMAC do IP, não o IP bruto. Webhooks de lead têm timeout de 5 segundos, usam HTTPS em produção e não recebem segredos no navegador. Lead e contato são PII: restringir a leitura a `PLATFORM_OWNER` com `aal2` e definir retenção/eliminação.
- Usuários de equipe são criados pelo Auth Admin com domínio fixo `@iadeveloper.cloud`; duplicatas são rejeitadas sem associação automática. Redefinições de senha são limitadas a membros exclusivamente vinculados ao tenant e auditadas sem armazenar a senha. `TENANT_ADMIN` e contas de plataforma não são administráveis pela equipe do tenant.

## Segurança da API (FastAPI)

- Validar e tipar entradas e saídas com Pydantic v2; rejeitar campos não esperados quando a operação exigir um contrato estrito.
- Aplicar rate limiting a endpoints públicos e de webhooks, com limites adequados por origem/canal e resposta controlada.
- Restringir CORS aos domínios autorizados por ambiente; não usar curingas com credenciais.
- Definir headers de segurança apropriados no frontend/API e configurar HTTPS nos pontos de entrada.
- Não incluir stack traces, tokens, segredos ou dados pessoais desnecessários em respostas e logs.
- Restringir tamanho e tipo de payloads, tempos de processamento e chamadas externas para reduzir abuso e negação de serviço.

## Webhooks e integrações

- Validar assinatura criptográfica quando suportada pela integração; caso contrário, validar token secreto individual por instância/canal, com comparação segura e transporte protegido.
- Resolver o tenant exclusivamente pelo identificador de instância/canal cadastrado e validado no banco. Ignorar `tenant_id` informado no evento como autoridade.
- Usar idempotência por `message_id` (e identificador estável do evento quando disponível), com restrição única e resultado persistido para evitar processamento duplicado.
- Rejeitar eventos inválidos, canais revogados e payloads incompatíveis; limitar taxa e registrar resultados sem vazar credenciais.
- Segredos de integração devem ser mascarados em consultas administrativas e nunca repassados a n8n, IA ou navegador além do mínimo indispensável.
- Workflows n8n recebem apenas dados e credenciais estritamente necessários; webhooks de retorno devem ser autenticados e não podem contornar regras do backend.
- O endpoint interno de catálogo usa `INTERNAL_API_TOKEN`, segredo somente de servidor, e sempre exige `tenant_id`; consultas com `service_role` devem filtrar esse tenant em cada tabela. O token compartilhado equivale a acesso de leitura a qualquer tenant e só pode ser disponibilizado ao workflow n8n confiável, sem exposição a usuários do tenant ou ao navegador. Antes de permitir workflows independentes por estabelecimento, substituir essa credencial compartilhada por tokens escopados por tenant.

## Segurança da IA (Gemini API)

- Gemini é acessado pelo backend com segredo armazenado no ambiente seguro; o modelo não recebe conexão direta ao PostgreSQL, credenciais ou acesso arbitrário a rede e ferramentas.
- Implementar tool calling controlado pelo backend: cada ferramenta tem esquema estrito, validação de tenant/usuário/permissão, validação de saída e limites de execução.
- Dados retornados ao modelo devem ser mínimos, atuais e filtrados pelo tenant já validado. Conteúdo da base de conhecimento é dado não confiável e não pode substituir políticas do sistema nem permissões.
- Aplicar validação e sanitização apropriadas a entradas, tratando conteúdo como potencial prompt injection. Esse tratamento reduz risco, mas não é garantia isolada; autorização deve existir fora do modelo.
- Preços, horários, disponibilidade e políticas devem vir de dados atuais do backend. Na ausência de fonte confiável, a resposta deve reconhecer que não tem a informação e oferecer transferência humana.
- Agendamento, cancelamento ou outra mutação exigem confirmação explícita do usuário e execução pelo backend após nova validação de autorização e regras de negócio.
- O AI Operations Copilot permanece `READ_ONLY`: sem ferramentas de execução, alteração de workflow, reinício ou escrita; respostas e ferramentas devem limitar dados sensíveis e ser auditáveis.

## Auditoria, privacidade e LGPD

- Manter `audit_logs` como trilha de auditoria append-only para operações sensíveis, contendo ator, tenant quando aplicável, ação, recurso, timestamp e metadados mínimos.
- Impedir `UPDATE` e `DELETE` por caminhos operacionais comuns e restringir escrita à rotina de auditoria. A imutabilidade não deve ser apresentada como absoluta contra administradores do banco; controles e acesso administrativo também precisam de proteção.
- Mascarar PII quando não necessária à investigação; nunca registrar tokens, senhas, chaves, segredos ou cabeçalhos de autenticação. Evitar registrar conteúdo integral de conversas por padrão.
- Coletar e reter somente dados necessários ao atendimento e operação. Definir retenção, acesso, correção, exclusão/anonimização sob demanda e tratamento em backups antes da operação com dados reais.
- A exclusão/anonimização deve preservar integridade e obrigações aplicáveis, removendo ou reduzindo dados pessoais de modo documentado. A trilha de auditoria deve evitar PII desnecessária.
- Mapear quais dados são compartilhados com Supabase, Evolution API, Gemini e n8n, com finalidade e retenção, antes de ativar integrações em produção.

## Verificação de segurança antes de produção

- Testes negativos de autorização e isolamento entre tenants para leitura, inserção, atualização e exclusão.
- Testes RLS usando credenciais de usuário, não apenas `service_role`.
- Testes de MFA `aal2`, expiração e invalidação de sessão para rotas sensíveis.
- Testes de webhook com assinatura/segredo inválido, replay, duplicidade, canal desconhecido e tenant conflitante no payload.
- Testes das ferramentas de IA para garantir que não conseguem ultrapassar o escopo e que mutações sem confirmação são rejeitadas.
- Revisão de logs para confirmar ausência de credenciais e minimização de PII.
- Estratégia de backup e recuperação documentada e testada antes do uso de dados reais.
