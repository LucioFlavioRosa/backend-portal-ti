# Implantação

A infra está no Terraform de `infra-painel-tecnologia`. `azure-pipelines.yml` fica inativo até a etapa 11.

## Ordem

1. `terraform init`, `terraform validate` e `terraform apply`. Esse Terraform nunca rodou: o `validate` vem antes de tudo.
2. `terraform output -raw pedido_entra_id`: abra o chamado com a administração do tenant. **Não aceite client secret.**
3. Preencha `entra_client_id` no `terraform.tfvars` e rode `terraform apply` de novo.
4. Publique as imagens e aponte os apps com os comandos de `terraform output comandos`.
5. Dispare as migrations: `az containerapp job start -g <rg> -n caj-migracoes-painel-tec-dev`.
6. Configure `SUPERUSUARIO_INICIAL_EMAIL` no Container App da API, grave o mesmo e-mail em `superusuario_inicial` (seção abaixo) e entre pelo SSO com essa conta.

## Primeiro superusuário

O e-mail da conta que vira superusuário no login vai em **dois lugares**, e os dois precisam
bater (sem diferença de maiúsculas):

1. `SUPERUSUARIO_INICIAL_EMAIL`, variável do Container App da API;
2. a tabela `superusuario_inicial`, gravada pelo administrador do Postgres (a aplicação não
   a lê nem grava, então uma credencial vazada do app não promove ninguém):

   ```sql
   insert into superusuario_inicial (email) values ('<e-mail>')
   on conflict (unica) do update set email = excluded.email, gravado_em = now();
   ```

A promoção vale **só enquanto não houver nenhum superusuário ativo**. Depois disso a variável não promove ninguém, e remover o perfil de
uma conta não a faz voltar. Os demais perfis se concedem pela administração de acessos.

**Recuperação:** se não sobrar nenhum superusuário ativo, grave o e-mail de uma conta de
confiança nos dois lugares, reinicie a revisão e entre com ela.

## Implantação da 0039 (perfis superusuário, comum e owner)

**Antes:** rode `python -m app.comandos.relatorio_de_perfis` (só lê) para ver o papel
antigo e o perfil novo de cada pessoa e quantos ativos estão sem responsável com conta.
Configure `SUPERUSUARIO_INICIAL_EMAIL` e grave o mesmo e-mail em `superusuario_inicial`
(depois das migrations) **antes** de entrar com a conta.
Na revisão que está no ar (imagem antiga), ponha `AUTORIZACAO_CACHE_SEGUNDOS=0` e espere a
revisão nova dela assumir: sem o cache, o código antigo relê o papel a cada pedido e para de
gravar no instante em que a 0039 roda. Depois do deploy, a imagem nova volta ao padrão.

**A janela.** O pipeline roda as migrations e só depois aponta o app; entre os dois, e até
a revisão nova assumir (Container Apps troca a revisão em poucos minutos), o **código
antigo** atende com o **banco novo**:

- quem tinha papel antigo já é **Comum**, que está ativa: continua entrando e lendo, mas
  **ninguém edita** (nenhum superusuário existe ainda, e o código antigo não conhece owner);
- com o cache de autorização desligado no passo anterior, ninguém grava com o papel
  antigo; sem esse passo, quem o tivesse no cache (até 5 minutos) ainda gravaria;
- quem entra pela primeira vez pelo grupo do Entra fica sem perfil (a função antiga procura
  a Leitura, que está inativa) e recebe Comum no login seguinte, já com o código novo;
- as perguntas restritas somem para todos, porque o código antigo só as mostra a
  `arquitetura` e `plataforma`.

Ninguém perde a **leitura** na janela. A **escrita** fica parada até o código novo subir
e a conta de `SUPERUSUARIO_INICIAL_EMAIL` entrar; depois disso, os owners editam os
próprios ativos, e os ativos sem responsável com conta só o superusuário edita até alguém
preencher os responsáveis.

**Se o app não subir** (as migrations passaram e a imagem nova falhou), o código antigo
segue no ar só com leitura. Ou se corrige e se implanta de novo, ou se volta atrás com
`scripts/reverter_0039.sql`, como administrador do Postgres: reativa os papéis antigos,
devolve o papel antigo (pela cópia em `papel_atribuicao_anterior`) só a quem ainda está com
a concessão Comum que a 0039 fez, e devolve as perguntas restritas a quem as lia. Quem teve
o acesso mudado depois (promovido, rebaixado) fica como está, e as torres não se mexem (a
0039 não as tocou). Nada se apaga, e o script pode rodar de novo.

## Grupo do Entra ID

Só o grupo do portal entra, e o portal lê o grupo para escolher responsáveis e conceder
acesso antes do primeiro login (`/api/diretorio/membros`, `/api/acessos/diretorio`).

1. **Só o grupo entra:** `exigir_atribuicao_de_usuario = true` no `terraform.tfvars`, e o
   grupo atribuído ao Enterprise Application do portal no Entra ID.
2. **Ler o grupo:** a permissão de **aplicação** `GroupMember.Read.All` da Microsoft Graph
   no App Registration, com consentimento de administrador do tenant. Em `entra.tf`, no
   `required_resource_access` do Microsoft Graph:

   ```hcl
   resource_access {
     id   = azuread_service_principal.msgraph[0].app_role_ids["GroupMember.Read.All"]
     type = "Role"
   }
   ```

   No modo "proprietário" (registro já existente), a administração do tenant inclui a
   permissão no registro e dá o consentimento.
3. **Qual grupo:** `ENTRA_GRUPO_ID` (o *Object ID* do grupo) no Container App da API.

Sem o passo 3, as telas dizem que o grupo não está configurado e o resto funciona. Sem o
passo 2, dizem que não foi possível ler o grupo (a Graph responde 403, que vai para o log).
`DIRETORIO_MOCK=true` (membros fictícios, só local) impede a subida em produção.

## Perfil pelo grupo do Entra (etapa GRP)

Desligado por padrão: o deploy não muda nada até a infraestrutura informar os grupos (A1).
Para ligar (`PERFIS-E-PERMISSOES.md` §8):

1. **Os grupos**, criados pelo cliente no Entra, e o app emitindo a claim `groups` no
   `id_token` (`group_membership_claims = ["SecurityGroup"]`).
2. **As variáveis** do Container App da API, todas identificadores (nenhum segredo):

   | Variável | Valor |
   |---|---|
   | `PERFIS_PELO_ENTRA` | `true` |
   | `ENTRA_GRUPO_SUPERUSUARIO_ID` | *Object ID* do grupo dos superusuários |
   | `ENTRA_GRUPO_OWNER_ID` | *Object ID* do grupo dos Owners |
   | `ENTRA_GRUPO_COMUM_ID` | *Object ID* do grupo Comum; sem ela, vale o `ENTRA_GRUPO_ID` |
   | `DOMINIOS_DA_AEGEA` | lista JSON dos domínios de e-mail da casa, ex.: `["aegea.com.br"]`. Obrigatória com o modo ligado: só é interno quem tem e-mail num deles |
   | `DOMINIOS_DE_PARCEIROS` | lista JSON, ex.: `["parceiro.com.br"]`. O cliente informa; vazia, todo externo segue o fluxo manual |

   Com o modo ligado, a aplicação recusa subir se faltar um dos três grupos, o
   `ENTRA_TENANT_ID` ou o `ENTRA_CLIENT_ID` (sem eles a Graph não é lida), o
   `DOMINIOS_DA_AEGEA` (sem ele ninguém seria interno), ou se dois perfis apontarem para o
   mesmo grupo. `AUTORIZACAO_CACHE_SEGUNDOS` passa a valer no máximo 300, e a entrada do
   cache nunca vive mais que a lista de membros de que veio: quem sai do grupo perde o
   perfil em até 5 minutos.
3. **A permissão da Graph** `GroupMember.Read.All` (de aplicação, com consentimento de
   administrador; a mesma da seção acima), e só ela. A identidade do contêiner lê os membros
   de cada um dos três grupos
   (`GET /groups/{id}/transitiveMembers/microsoft.graph.user?$select=id`) e guarda a lista
   por até 5 minutos: uma leitura por grupo a cada 5 minutos, não uma por pedido. Quem saiu
   do grupo ou foi apagado do Entra não está em lista nenhuma e perde o perfil. Se a Graph
   cai, vale o último perfil de cada pessoa e o log registra; a falha fica guardada por
   30 segundos, e um membro sem `id` ou uma página que falha tornam a lista toda indisponível.
4. **As declarações opcionais `acct` e `upn` no `id_token`** do registro do aplicativo
   (*Token configuration* → *Add optional claim* → ID): recomendadas. O que classifica a
   conta é o domínio do e-mail (`DOMINIOS_DA_AEGEA`); `acct` = 1 ou `#EXT#` no UPN só
   reforçam: com elas, o convidado com e-mail de domínio da casa também é convidado. Sem
   elas, quem tem e-mail fora da casa continua convidado.
5. **As contas que já existem** ficam sem classificação (`convidado` nulo) até entrar uma
   vez com o modo ligado, salvo as que já tinham acesso externo ou `#EXT#` no e-mail, que a
   0052 marca como convidadas. Conta sem classificação não ganha nem perde perfil pelo
   grupo, e a tela não lhe dá acesso.
6. **O primeiro superusuário** passa a vir do grupo: `SUPERUSUARIO_INICIAL_EMAIL` deixa de
   valer com o modo ligado. Para recuperar o acesso, desligue o modo e use a seção
   "Primeiro superusuário".

## Ambiente novo

O banco nasce sem dado de negócio. Antes de registrar ativos, o administrador concede os papéis e cadastra áreas, torres, N2 e pessoas: o registro exige ao menos uma área que usa.

## Capacidade

O requisito é de 200 pessoas em paralelo no pico. Os números medidos e a decisão pendente estão em `docs/handoff/PENDENCIAS.md`, item T9.
