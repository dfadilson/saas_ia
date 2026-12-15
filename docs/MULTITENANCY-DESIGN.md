# Desenho de Multitenancy

## Objetivo e escopo

Este documento define as regras de isolamento do SaaS IA para Pet Shops e Barbearias. A aplicação e o PostgreSQL são compartilhados; o isolamento entre estabelecimentos é lógico e obrigatório. Este desenho não substitui políticas RLS, validações no backend ou testes de segurança.

## Estratégia de dados

- Modelo: **Shared Database, Shared Schema** no PostgreSQL do Supabase.
- Toda tabela de domínio pertencente a um estabelecimento deve ter `tenant_id UUID NOT NULL`.
- Tabelas globais de plataforma e tabelas de identidade sem escopo de estabelecimento são exceções explícitas; não devem receber um `tenant_id` artificial. Vínculos entre usuários e estabelecimentos devem ser representados em `tenant_memberships`.
- Tabelas multi-tenant devem ter chave única `(tenant_id, id)` e usar chaves estrangeiras compostas `(tenant_id, referenced_id)` para referências a outros registros de domínio. Isso impede referências cruzadas entre estabelecimentos mesmo quando a aplicação erra o filtro.
- O catálogo segue esse padrão: variantes referenciam serviços por `(tenant_id, service_id)`; regras de raça referenciam tanto `tenant_breeds` quanto `services` com `tenant_id`; pets referenciam `tenant_breeds` no mesmo escopo.
- `tenant_id` é definido e validado pelo backend a partir da identidade e do vínculo autorizado. Não é aceito como autoridade quando vier apenas de header, query string ou payload do cliente.
- IDs não substituem autorização: UUIDs difíceis de adivinhar não impedem acesso indevido.

## Isolamento no PostgreSQL

- RLS deve estar habilitado e forçado em toda tabela multi-tenant: `ALTER TABLE ... ENABLE ROW LEVEL SECURITY;` e `ALTER TABLE ... FORCE ROW LEVEL SECURITY;`.
- Cada política deve negar por padrão e limitar leitura e escrita ao tenant autorizado e à ação permitida. Políticas precisam cobrir `SELECT`, `INSERT`, `UPDATE` e `DELETE` conforme a necessidade real do recurso.
- Para requisições autenticadas de usuário, o contexto de identidade deve vir do JWT Supabase validado (`auth.uid()`); o vínculo ativo deve ser consultado em `tenant_memberships`. Um tenant claim só pode ser usado se for emitido por fonte confiável e sua associação continuar validada.
- As consultas da API para operações normais devem preservar o contexto do usuário (por exemplo, encaminhando o JWT do usuário ao Supabase/PostgreSQL conforme o mecanismo adotado), além de validar permissões no FastAPI. A política RLS é uma segunda barreira, não substitui as regras do backend.
- `FORCE ROW LEVEL SECURITY` não restringe papéis com `BYPASSRLS`, incluindo o uso de `service_role`. Esse acesso privilegiado precisa ser tratado como exceção confiável e limitado no backend.
- Não usar um `SET` de contexto de tenant controlável pelo cliente como prova de autorização. Qualquer mecanismo de contexto definido pelo backend precisa garantir que clientes não possam escolher ou falsificar esse valor.

## Resolução do contexto

### Portal / aplicação autenticada

1. O backend valida o JWT do Supabase Auth: assinatura, emissor, audiência, validade e identidade do usuário.
2. O backend consulta `tenant_memberships` para confirmar que o usuário pertence ao estabelecimento e obter seu papel e atributos de vínculo.
3. Se o usuário participar de mais de um estabelecimento, a seleção solicitada é apenas uma indicação; o backend valida que existe vínculo ativo para aquele tenant.
4. O backend calcula o contexto autorizado para a requisição e valida o acesso ao recurso. Nunca confia somente no `tenant_id` recebido do frontend.
5. A consulta ao banco mantém o contexto autenticado/RLS. Toda operação de escrita também valida relações e IDs dentro do mesmo tenant.

### Webhooks externos (por exemplo, Evolution API)

1. Validar assinatura do provedor quando disponível; caso contrário, validar o token secreto individual do canal/instância e aceitar tráfego somente pelo transporte seguro configurado.
2. Resolver a instância/canal cadastrado no banco a partir do identificador recebido e validado. O `tenant_id` vem desse cadastro, nunca do corpo do webhook.
3. Rejeitar instâncias desconhecidas, revogadas ou inconsistentes antes de processar conteúdo.
4. Registrar o recebimento com identificador do evento e resultado da validação sem registrar tokens, credenciais ou conteúdo pessoal desnecessário.

## Uso de `service_role`

- A chave `service_role` pode existir somente em ambiente de backend confiável; nunca no frontend, logs, repositório ou configuração entregue ao cliente.
- Seu uso fica restrito a operações sistêmicas que não possam preservar o JWT de usuário, como localizar o canal autenticado e aceitar um webhook antes de existir sessão de usuário.
- Após resolver o tenant, toda leitura/escrita deve aplicar filtro explícito de `tenant_id`, validar o estado do canal e registrar ator/sistema, ação, recurso e tenant em auditoria.
- Preferir operações pequenas e específicas, com dados validados e escopo limitado. Não expor consultas arbitrárias ou credenciais de serviço a workflows ou agentes de IA.
- O caminho privilegiado deve ter testes próprios de isolamento, incluindo tenant desconhecido, canal revogado e IDs de recursos pertencentes a outro tenant.

## Testes obrigatórios

- Usuário do tenant A não lê, altera nem exclui dados do tenant B, inclusive usando IDs conhecidos.
- Inserção no tenant A não pode referenciar cliente, serviço, profissional ou agendamento do tenant B.
- Usuário sem vínculo ativo não acessa o tenant; membro de mais de um tenant só acessa o tenant autorizado na requisição.
- Webhook não escolhe tenant pelo payload e não processa canal inválido/revogado.
- Acesso por `service_role` aplica filtros explícitos e gera auditoria; políticas RLS são exercitadas com credenciais de usuário, pois a chave de serviço pode ignorá-las.
- Testar separadamente políticas e caminhos de leitura, inserção, atualização e exclusão aplicáveis.
