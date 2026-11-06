# Prompt para o Claude Code

Cole na primeira mensagem, na raiz do repositório `back-painel-tecnologia`, com
este pacote em `docs/handoff/` e `CLAUDE.md` e `CONTEXT.md` na raiz. Tenha à mão,
em pastas vizinhas, uma cópia do `back-reputacional` e da
`infra-painel-tecnologia`.

---

Preciso construir o **back-end em FastAPI** do Portal de TI / Mapa de
Tecnologia da Aegea. O front já existe e foi escrito em paralelo. O back
precisa atender **todas** as telas e regras do protótipo
(`docs/handoff/prototipo/prototipo-mapa-tecnologia_v55.html`) e rodar na infra
de `../infra-painel-tecnologia`.

O pacote está em `docs/handoff/`:

- `REGRAS-DE-NEGOCIO.md`: as regras, com critério de aceite. **Documento
  principal.**
- `ARQUITETURA.md`: o que copiar do `../back-reputacional`, as camadas e o
  encaixe na infra.
- `MODELO-DE-DADOS.md`: as tabelas e a ordem das migrations.
- `API.md`: as rotas, tela a tela, com a permissão de cada uma.
- `PERFIS-E-PERMISSOES.md`: papéis e bandeiras.
- `CARGA-INICIAL.md`: o comando de carga e a conferência.
- `PLANO-DE-TESTES.md`: os 76 cenários do QA do protótipo, convertidos.
- `PLANO-DE-ENTREGA.md`: as etapas, um PR por etapa.
- `PENDENCIAS.md`: o que não está decidido.
- `referencias/`: perguntas, vocabulários, o código das regras do protótipo e
  os JSONs da carga.

**Regras:**

1. Siga o `CLAUDE.md`. As camadas, as migrations em SQL puro, `SessaoDoPedido`,
   os erros de domínio e a ausência total de segredo não são opcionais.
2. **Não reescreva a plataforma.** Segurança, sessão, OIDC, banco com token,
   Blob, auditoria, observabilidade e CI vêm do `../back-reputacional`
   (`ARQUITETURA.md` §1). Copie, adapte o mínimo e mantenha os testes.
3. Confira os cinco ajustes de `../infra-painel-tecnologia/ajustes/back/AJUSTES.md`
   e as variáveis que `container_apps.tf` entrega. Não crie variável que a infra
   não entrega sem me avisar.
4. **Toda conta é do servidor e é função pura em `app/dominio/`.** A regra de
   referência é o protótipo: abra o HTML no navegador e leia
   `referencias/regras-do-prototipo.js`. Onde o `.md` e o protótipo discordarem,
   vale o `.md`, e a diferença vai para `PENDENCIAS.md`.
5. Nunca grave resposta que uma pessoa não deu, a não ser os derivados de
   `REGRAS-DE-NEGOCIO.md` §6, marcados com a origem.
6. O critério de pronto de cada etapa é a coluna "Pronto quando" do
   `PLANO-DE-ENTREGA.md` mais os cenários do `PLANO-DE-TESTES.md`.
7. Onde a especificação não decide, **pergunte**. Não escolha por mim.
8. Ao fim de cada etapa, abra o PR com: o que entrou, os cenários cobertos, o
   que mudou em `API.md` por causa do front e as pendências novas. Depois
   espere a revisão do Codex.

**Comece sem escrever código:**

a) Leia `../back-reputacional` e me mostre a lista de arquivos que você vai
   copiar, adaptar e deixar de fora, conferindo com `ARQUITETURA.md` §1.

b) Leia o cliente HTTP do front (vou indicar o caminho) e me mostre, para cada
   grupo de rotas de `API.md`, o que o front já chama, com que nome e com que
   forma, e onde há diferença.

c) Proponha o PR da etapa 0.
