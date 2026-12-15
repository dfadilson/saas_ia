# Matriz de Identidade e Permissões (IAM)

## Modelo

RBAC é a base estrutural. ABAC é leve e usa atributos do vínculo autenticado (`user_id`, `professional_id`, `driver_id`) para limitar registros atribuídos. O backend valida identidade, papel, tenant e atributos em cada operação; o frontend apenas apresenta opções de interface.

O acesso é negado por padrão. Uma permissão não listada não é concedida. RLS e chaves estrangeiras compostas complementam a autorização da API.

## Papéis

### Plataforma (escopo global)

- `PLATFORM_OWNER`: administração da plataforma; MFA TOTP obrigatório e verificado pelo backend (`aal2`) nas rotas sensíveis.
- `PLATFORM_SUPPORT`: leitura diagnóstica e suporte operacional com auditoria obrigatória. Não altera dados financeiros nem regras de negócio do tenant sem fluxo formal, consentimento/justificativa e autorização específica. A matriz não concede esse fluxo formal automaticamente.
- `PLATFORM_AGENT`: papel técnico do AI Operations Copilot, estritamente `READ_ONLY` no MVP. Não executa comandos, workflows, reinícios ou mutações.

Papéis de plataforma são concedidos fora do escopo operacional do tenant. Acesso a dados de um tenant deve ter motivo, escopo limitado e auditoria. Não presumir impersonação ou acesso irrestrito de suporte.

### Estabelecimento (escopo isolado por `tenant_id`)

- `TENANT_ADMIN`: gestão do estabelecimento, membros, WhatsApp, conhecimento e configurações; MFA TOTP obrigatório e verificado pelo backend (`aal2`) nas rotas sensíveis.
- `MANAGER`: gestão operacional de agenda, serviços, profissionais, clientes, pets, conhecimento e leva e traz; não altera plano/billing nem exclui o tenant.
- `RECEPTIONIST`: atendimento, cadastro de clientes/pets, criação/edição de agendamentos, transferência humana e visualização do leva e traz.
- `PROFESSIONAL`: visualiza a própria agenda e detalhes dos pets/serviços atribuídos; ABAC exige `professional_id == current_user.professional_id`.
- `DRIVER`: visualiza e atualiza somente status de coletas/entregas atribuídas; ABAC exige `driver_id == current_user.driver_id`.

`TENANT_ADMIN` e `MANAGER` podem criar contas de equipe no domínio `@iadeveloper.cloud`, alterar papéis locais, ativar/desativar e redefinir senhas no próprio tenant. As operações de `TENANT_ADMIN` exigem `aal2`; gerente não pode atribuir, alterar, desativar ou redefinir senha de `TENANT_ADMIN`. Contas de plataforma são sempre protegidas contra gestão local. O sistema rejeita e-mails já existentes sem vincular contas automaticamente. O `PLATFORM_OWNER` cria tenants e seu administrador inicial, e acessa os painéis globais de leads/monitoramento com `aal2`.

## Legenda

- **G**: gestão operacional permitida dentro do tenant, sujeita às regras do recurso.
- **R**: leitura limitada ao escopo descrito.
- **A**: leitura e atualização de status apenas em registros atribuídos via ABAC.
- **—**: sem permissão concedida por esta matriz.
- Plataforma **não recebe acesso automaticamente** aos recursos dos tenants. `PLATFORM_OWNER` tem administração global da plataforma, mas leitura de conteúdo de tenant deve seguir acesso privilegiado explícito e auditado.

## Matriz: recurso × papel

| Recurso | PLATFORM_OWNER | PLATFORM_SUPPORT | PLATFORM_AGENT | TENANT_ADMIN | MANAGER | RECEPTIONIST | PROFESSIONAL | DRIVER |
|---|---|---|---|---|---|---|---|---|
| Tenants | G (plataforma) | R diagnóstico | R diagnóstico | G (próprio; sem exclusão implícita) | R (próprio) | R (próprio) | R (próprio) | R (próprio) |
| Usuários / membros | G (plataforma) | R diagnóstico | R diagnóstico | G (equipe local; `TENANT_ADMIN` protegido) | G (equipe local; sem `TENANT_ADMIN`) | — | — | — |
| Clientes e pets | Acesso privilegiado auditado | R diagnóstico auditado | R mínimo e sanitizado | G | G | G operacional | R atribuídos à própria agenda | R mínimos para transporte atribuído |
| Serviços | Acesso privilegiado auditado | R diagnóstico auditado | R mínimo e sanitizado | G | G | R | R atribuídos à agenda | R mínimos se necessários à entrega |
| Agenda | Acesso privilegiado auditado | R diagnóstico auditado | R mínimo e sanitizado | G | G | G operacional | R próprios; pode avançar somente estados permitidos em seus agendamentos | R somente dados mínimos ligados à tarefa atribuída |
| Leva e traz | Acesso privilegiado auditado | R diagnóstico auditado | R mínimo e sanitizado | G | G | R | R se atribuído ao atendimento | A por `driver_id` |
| Base de conhecimento | Acesso privilegiado auditado | R diagnóstico auditado | R mínimo e sanitizado | G | G | R | R conforme necessidade de atendimento | — |
| Configurações WhatsApp | Acesso privilegiado auditado | R diagnóstico auditado; sem segredos | R estado não sensível | G; segredos mascarados | R estado operacional; sem segredos | R estado básico | — | — |
| Logs de auditoria | G (plataforma; trilha preservada) | R diagnóstico auditado | R somente leitura e sanitizada | R do próprio tenant | R operacional do próprio tenant | — | — | — |

As células de plataforma não autorizam exportação ampla nem acesso a segredos. Acesso privilegiado a dados de tenant deve ser implementado de forma explícita, limitado e auditado. Credenciais de integração nunca são retornadas em leituras de configuração.

## Regras de autorização

- Validar JWT e estado de MFA exigido antes de executar ações sensíveis. Para perfis obrigados a MFA, conferir `aal2` no backend; ocultar botão no frontend não é controle.
- Determinar tenant por vínculo ativo em `tenant_memberships`; checar papel e atributos desse vínculo em cada operação.
- Aplicar ABAC no servidor e limitar campos retornados ao mínimo necessário, especialmente para profissional e motorista.
- Mudanças sensíveis exigem confirmação humana conforme as regras do produto; a IA não recebe permissão própria para contornar autorização.
- `PLATFORM_AGENT` é somente leitura também na camada de ferramentas disponíveis; não oferecer ferramentas de mutação e não confiar apenas em instrução de prompt.
- Registrar ações administrativas e de suporte, incluindo ator, tenant alvo quando aplicável, ação, recurso, motivo e timestamp, sem tokens, senhas ou PII desnecessária.
- Esta matriz é a política inicial proposta. Mudanças de papéis ou concessões devem ser revisadas antes de implementação.
