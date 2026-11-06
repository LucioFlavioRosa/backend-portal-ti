# Segurança

## Sem segredo de serviço

Postgres, Blob, App Insights e a troca do `code` no SSO usam a identidade gerenciada do contêiner. A aplicação não tem campo para senha, chave ou client secret. A única exceção é `SESSAO_SECRETA`, que assina o cookie e não autentica serviço nenhum.

Em produção, a API recusa subir se `ENTRA_CLIENT_SECRET` aparecer no ambiente, mesmo vazio.

## Entrada

- **SSO do Entra ID** com authorization code e PKCE. O `id_token` é validado contra as chaves do tenant, e nada dele é guardado depois.
- **Primeiro login:** o usuário nasce sem papel e não entra até alguém conceder.
- **Sessão:** cookie `httpOnly`, assinado, com id e prazo. Papel e escopo vêm sempre do banco.
- **Sem sessão válida:** 401. Com sessão e sem permissão: 403.

## Autorização

Três perguntas separadas: `papel` diz o que a pessoa pode fazer, `usuario_escopo` em quais torres escreve e `acesso_expira_em` até quando. As regras leem as bandeiras do papel, nunca o nome dele.

A fronteira de autorização é a aplicação. `conceder_acesso`, no banco, garante estado válido, versão otimista e trilha, mas não barra quem tem a credencial da aplicação.

O cache de autorização dura 5 minutos. Revogação pela tela vale no ato na réplica que a atendeu; nas outras, e em alteração direta no banco, vale quando o cache vence.

## CSRF

Dupla submissão: o token fica no cookie e precisa voltar no cabeçalho `X-CSRF-Token` em toda escrita. O front lê o token no corpo de `/api/eu`, o que outra origem não consegue.

## Banco

- A aplicação entra como `painel_app`: lê tudo, escreve só o que cada migration concede e apaga só linhas filhas.
- Autorização se altera só por `conceder_acesso`.
- `usuario_auditoria` é escrita por gatilho, e a aplicação só lê.
- `acesso_log` só cresce.
- O portal nunca fica sem administrador: operações que tirariam o último são recusadas.

## Superfície HTTP

- A conferência de subida recusa, em produção, mock ligado, segredo padrão, CORS impróprio, banco local ou sem TLS e limite de taxa desligado.
- Limite de taxa por IP e por usuário, em memória, por réplica.
- Corpo limitado a 1 MB, exceto rotas de arquivo declaradas em `_CAMINHOS_DE_UPLOAD`.
- `/api/docs` e `/api/openapi.json` não existem em produção.
- Erros não ecoam identificador nem revelam regra de permissão a quem é externo.

## Arquivos

O contêiner é privado e o download passa sempre pela API, com a permissão conferida a cada pedido. Há lista de tipos aceitos e conferência dos primeiros bytes, mas não há antivírus.
