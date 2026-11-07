# Implantação

A infra está no Terraform de `infra-painel-tecnologia`. `azure-pipelines.yml` fica inativo até a etapa 11.

## Ordem

1. `terraform init`, `terraform validate` e `terraform apply`. Esse Terraform nunca rodou: o `validate` vem antes de tudo.
2. `terraform output -raw pedido_entra_id`: abra o chamado com a administração do tenant. **Não aceite client secret.**
3. Preencha `entra_client_id` no `terraform.tfvars` e rode `terraform apply` de novo.
4. Publique as imagens e aponte os apps com os comandos de `terraform output comandos`.
5. Dispare as migrations: `az containerapp job start -g <rg> -n caj-migracoes-painel-tec-dev`.
6. Entre pelo SSO e conceda o papel ao primeiro administrador.

## Primeiro administrador

O primeiro login cria o usuário sem papel. Depois dele, rode como administrador Entra do Postgres:

```sql
update usuario
   set papel_id = (select id from papel where codigo = 'plataforma'),
       acesso_irrestrito = true,
       papel_concedido_em = clock_timestamp()
 where email = '<e-mail da pessoa>';
```

Os demais acessos se concedem pela administração de acessos.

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

## Ambiente novo

O banco nasce sem dado de negócio. Antes de registrar ativos, o administrador concede os papéis e cadastra áreas, torres, N2 e pessoas: o registro exige ao menos uma área usuária.

## Capacidade

O requisito é de 200 pessoas em paralelo no pico. Os números medidos e a decisão pendente estão em `docs/handoff/PENDENCIAS.md`, item T9.
