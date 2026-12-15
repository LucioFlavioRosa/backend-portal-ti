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

## Perfil pelo grupo do Entra (`PERFIS_PELO_ENTRA`)

Com o modo ligado, **quem está em cada grupo é decisão da infraestrutura / equipe do Entra**; o
portal só lê o perfil da claim `groups` no login. Antes de ligar:

1. **Migration 0055** aplicada (função `aplicar_perfil_do_grupo`, execução só para `painel_app`).
2. **Três grupos de segurança diferentes** no Entra, um por perfil, atribuídos ao Enterprise
   Application do portal. Os *Object IDs* vão em `ENTRA_GRUPO_SUPERUSUARIO_ID`,
   `ENTRA_GRUPO_OWNER_ID` e `ENTRA_GRUPO_COMUM_ID`. A subida em produção recusa grupo
   faltando ou repetido.
3. **App Registration** com `groupMembershipClaims = ApplicationGroup`: o token traz só os
   grupos atribuídos ao app, e nunca passa do limite de cerca de 200 que o troca por
   `_claim_names` (overage). Token sem a lista de grupos nega o acesso (`sem_grupo_do_portal`).
4. **Infra mantém ao menos uma pessoa do TI no grupo Superusuário.** O portal não protege o
   último superusuário no modo ligado: se o grupo ficar vazio, ninguém administra o portal. A
   recuperação é pelo Entra, não pela tela.
5. **A infra decide quem entra em cada grupo.** Quem não está em nenhum não entra no portal.
   Convidados e parceiros, domínios e prazos ficam por conta da infra (fora do portal).
6. Ligar `PERFIS_PELO_ENTRA=true`. Cookies emitidos antes de ligar seguem valendo até vencerem
   (8 horas); o primeiro login depois de ligar aplica o grupo e, se o perfil mudar, derruba os
   cookies antigos da conta.

**Revogação.** Tirar alguém do grupo vale no próximo login da pessoa, no máximo a duração da
sessão (8 horas). Para cortar antes, desative a conta na tela de Acessos.

## Ambiente novo

O banco nasce sem dado de negócio. Antes de registrar ativos, o administrador concede os papéis e cadastra áreas, torres, N2 e pessoas: o registro exige ao menos uma área que usa.

## Capacidade

O requisito é de 200 pessoas em paralelo no pico. Os números medidos e a decisão pendente estão em `docs/handoff/PENDENCIAS.md`, item T9.
