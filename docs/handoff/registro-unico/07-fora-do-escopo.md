# 07 · Fora do escopo

Não faça, mesmo que o HTML sugira, e não deixe pela metade. Cada item que o HTML mostra e que está aqui tem a
sua dúvida em `08-duvidas.md`.

- **Novos campos, tabelas, colunas ou migrations** para guardar: família do produto, owner da aplicação em
  texto livre, BP de negócio, "empresa terceira", "como as pessoas entram", canal de acesso em texto, tecnologias
  de base em texto, tipo declarado, status diferente de `em-uso`.
- **Ampliar o catálogo de funções de negócio** (os 115 nomes do HTML, o bloco "Funções técnicas", os quatro
  nomes renomeados). Isso é migration de dados e pede decisão (como a P74).
- **Mudar vocabulários do back** (tolerância, meio, frequência, opções de suporte): valem os do back.
- **Fluxo de validação** ("A validar", e-mail ao owner e ao líder da torre, aprovação do registro).
- **Rascunho persistido** (salvar e retomar depois, em servidor ou no navegador).
- **Registro de ativo com situação diferente de `em-uso`.**
- **Cadastro de pessoa nova por quem não é superusuário**, fora do responsável técnico e do de
  negócio digitados (revisto na D20-rev, 15/12/2026: esses dois aceitam nome e e-mail opcional).
- **Mudar** `confirmar`, `reclass`, a ficha, o editor da ficha, o selo, a fila de classificação, as
  pré-checagens do registro, o Inventário de Agentes de IA.
- **Importação de ativos em lote** (a importação existente não muda).
- Qualquer coisa de **infraestrutura, pipeline e CI** (workflow, Dockerfile, gates, `quality-gates.toml`).
- **Push, PR, tag, merge, `v0`**: o dono do produto faz.
- Mexer no outro repositório: o back não escreve no front, e o front não escreve no back. A única ponte é a
  pasta `saida-do-back` do pacote (OpenAPI e relatório).
