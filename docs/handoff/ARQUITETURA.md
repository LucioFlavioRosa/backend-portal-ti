# Arquitetura do back

## 1. Ponto de partida: o esqueleto do back-reputacional

O `back-reputacional` já resolveu, com teste, tudo o que não é regra de
negócio: SSO pelo Entra ID sem segredo, sessão assinada, CSRF, limite de taxa,
cabeçalhos de segurança, conferência de subida em produção, token do Entra ID
como senha do Postgres, Blob com identidade gerenciada, trilha de auditoria por
gatilho, papel restrito de banco, CI com matriz de Postgres e imagem Docker sem
root.

**Não reescreva isso.** O repositório novo nasce copiando a plataforma e
deixando o CRM para trás.

### 1.1 Copiar como está

| Caminho no back-reputacional | Observação |
|---|---|
| `app/seguranca/` (os 8 módulos) | `oidc.py` já tem `client_assertion`; `identidade_azure.py` já existe |
| `app/banco/sessao.py`, `autoria.py`, `gravar.py` | `SessaoDoPedido`, carimbo de autor, colisão de índice → mensagem |
| `app/armazenamento/blob.py` | trocar só as árvores de caminho (§5) |
| `app/api/erros.py`, `app/dominio/erros.py` | política de mensagem por tipo de erro |
| `app/dominio/identidade.py` | `UsuarioAtual`, `Perfil` |
| `app/casos_de_uso/provisionar_usuario.py`, `registrar_acesso.py`, `administrar_acessos.py` | provisionamento pelo SSO, trilha de acesso, concessão com versão otimista |
| `app/api/acesso.py` | `/api/auth/*`, `/api/eu`, `/api/acessos*` |
| `app/observabilidade.py` | ver o ajuste 5 da §3 |
| `Dockerfile`, `.dockerignore`, `.github/workflows/ci.yml`, `azure-pipelines.yml` | trocar nomes |
| `tests/varredura_de_imports.py` | o apoio dos testes de camada |
| testes de plataforma | `test_oidc`, `test_sessao`, `test_sessao_do_pedido`, `test_protecao_http`, `test_cors_cobre_as_rotas`, `test_limite_de_taxa`, `test_verificacao_de_producao`, `test_token_no_lugar_da_senha`, `test_arquivo_no_blob`, `test_recusa_de_login`, `test_desativar_conta`, `test_cache_de_autorizacao`, `test_autorizacao`, `test_acesso_http`, `test_administrar_acessos`, `test_papel_restrito`, `test_schema_bate_com_migration`, `test_as_camadas_sao_respeitadas`, `test_os_comandos_sao_pontos_de_entrada`, `test_dependencias_travadas`, `test_politica_de_erro`, `test_observabilidade` |

### 1.2 Copiar e adaptar

| Caminho | O que muda |
|---|---|
| `main.py` | só as rotas e tabelas deste domínio. A ordem dos middlewares fica igual. O título passa a ser "Portal de TI · Mapa de Tecnologia" |
| `app/configuracao.py` | sai o que é do CRM (`mercado_lancado`, `leitura_orcamento_de_memoria`, `teto_do_pareamento` etc.). `blob_contenedor` passa a ter padrão `arquivos`. O banco padrão passa a ser `painel_tecnologia` |
| `app/api/dependencias.py` | as dependências de portal (`exigir_portal_crm` etc.) saem; entram as de `PERFIS-E-PERMISSOES.md` |
| `app/dominio/politica.py` | reescrito com as regras de `PERFIS-E-PERMISSOES.md` |
| `app/banco/tabelas_acesso.py` | as bandeiras novas de `papel` |
| migrations de plataforma | `0003_acesso`, `0005_auditoria`, `0009_papel_da_aplicacao`, `0010_ultimo_administrador` e `0096_so_se_entra_pelo_sso` viram as **primeiras** migrations do repositório novo, já no estado final: sem `senha_hash` e com `entra_object_id not null`. A trilha de interação sai; entra a de ativo (`MODELO-DE-DADOS.md` §9) |
| `docker-compose.yml`, `.env.example` | banco `painel_tecnologia`, Azurite com contêiner `arquivos`. **Remover `ENTRA_CLIENT_SECRET`** do exemplo |
| `README.md`, `docs/SEGURANCA.md`, `docs/DEPLOY.md` | partir dos atuais e reescrever as partes de domínio |

### 1.3 Não trazer

Tudo de CRM, Score, Lentes, Mercado, Riscos, Referências, Alegações,
importação de agendas e menções, e os semeadores de lá. Não traga também
`senha_hash` nem a rota `/api/auth/senha`: este portal nasce só com SSO.

## 2. Pastas e contextos

As pastas são **camadas**. Os arquivos dentro delas levam o nome do
**contexto**. Quem procura "o selo" acha `selo.py` em cada camada.

| Contexto | `dominio/` | `casos_de_uso/` | `banco/` | `api/` |
|---|---|---|---|---|
| vocabulário | `vocabulario.py` (naturezas, gestões, camadas, hospedagens, situações, criticidades, tolerâncias) | — | `tabelas_dicionarios.py` | `dicionarios.py` |
| organização | `organizacao.py` | `manter_organizacao.py` | `tabelas_organizacao.py` | `organizacao.py` |
| ativo e Camada 1 | `ativo.py`, `nome_do_ativo.py` | `registrar_ativo.py`, `editar_paisagem.py`, `desativar_ativo.py` | `tabelas_ativos.py`, `repositorio_ativos.py` | `ativos.py` |
| classificação | `classificacao.py` (regra de natureza, funil, camada de arquitetura) | `concluir_classificacao.py` | — | `classificacao.py` |
| profundidade | `profundidade.py` | — | `tabelas_triagem.py` | (dentro de `ativos.py`) |
| ficha | `perguntas.py` (aplicabilidade, texto por gestão), `derivados.py`, `completude.py` | `responder_ficha.py` | `tabelas_ficha.py` | `ficha.py` |
| dependências e impacto | `dependencias.py`, `simulacao.py` | `registrar_dependencias.py` | `tabelas_dependencias.py` | `dependencias.py`, `impacto.py` |
| divergências | `divergencias.py` | `resolver_divergencia.py` | `tabelas_divergencias.py` | `divergencias.py` |
| selo | `selo.py` | `aprovar_selo.py` | `tabelas_selo.py` | `selo.py` |
| reclassificação | `reclassificacao.py` | `pedir_reclassificacao.py`, `decidir_reclassificacao.py` | `tabelas_reclassificacao.py` | `reclassificacao.py` |
| catálogo | `catalogo.py` (situação de suporte, radar, exceção, nome de tecnologia) | `cadastrar_tecnologia.py`, `definir_radar.py`, `ligar_tecnologia.py`, `aceitar_excecao.py` | `tabelas_catalogo.py` | `catalogo.py` |
| capabilities | `capabilities.py` | — | `tabelas_capabilities.py` | `capabilities.py` |
| leituras | `inicio.py`, `cobertura.py`, `plataformas.py`, `risco_tecnologico.py` | `ler_inicio.py`, `ler_avaliacao.py` | `consultas_leituras.py` | `inicio.py`, `tech_for_business.py`, `tech_for_tech.py`, `avaliacao.py`, `busca.py` |
| histórico | — | — | `tabelas_historico.py` | `historico.py` |
| carga | `carga.py` (mapeamento puro) | `carregar_inventario.py` | — | — (é comando) |

`app/comandos/`: `semear_desenvolvimento.py`. `carregar_inventario_inicial.py` está adiado, com a carga (`CARGA-INICIAL.md`).

### 2.1 Uma invariante que sustenta as leituras

**A base é uma só.** `app/casos_de_uso/base_do_inventario.py` monta a lista de
ativos com as mesmas funções da ficha, e `app/dominio/inventario.py` define o
`Recorte` (torre e situação), **único** filtro das contagens (decisão T13). Toda
contagem de toda tela usa o mesmo recorte. O QA do protótipo conferiu, por exemplo, que "152 sistemas em uso" no
Início é o mesmo número da base filtrada e do Tech for Business; uma consulta
que monte `where` próprio quebra essa garantia sem ninguém ver.

### 2.2 Onde a conta mora

Toda regra do `REGRAS-DE-NEGOCIO.md` é função pura em `dominio/`, que recebe
um objeto de domínio já carregado (`FichaDoAtivo`) e devolve o resultado.
`casos_de_uso/` carrega do banco, chama o domínio e grava. Assim cada regra se
testa com dicionário Python, sem banco, e o mesmo código serve à tela e à
carga.

**Calculado a cada leitura, nunca gravado:** pendências, completude,
divergências abertas, estado do selo, situação de suporte e simulação. Gravar
derivado cria duas verdades. Se a leitura ficar lenta, faça cache com
invalidação, não coluna.

**Gravado:** classificação, triagem, respostas (com a origem), aprovações de
selo e quebras, resoluções de divergência, pedidos de reclassificação, catálogo
e radar, exceções, dependências.

## 3. Encaixe na infra (`infra-painel-tecnologia`)

| Recurso | Como o back o usa |
|---|---|
| Container App `ca-back` (interno, porta 8000) | `uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1`. Sondas em `/api/saude` |
| Container App `ca-front` (nginx) | serve o SPA e repassa `/api` para o back. O navegador vê uma origem só |
| Job `caj-migracoes` | roda `scripts/migrar.py` **na imagem do back**, lendo `/aplicacao/app/banco/migrations/*.sql` em ordem alfabética. Ele mantém `migracao_aplicada` e concede `painel_app` ao principal do `id-back` |
| Postgres Flexible 17, só Entra ID | banco `painel_tecnologia`. Extensões liberadas: `pgcrypto`, `citext`, `pg_trgm`. Usuário = nome da identidade, senha = token |
| Storage, contêiner `arquivos`, chave desligada | evidências e anexos da ficha, pela identidade do contêiner |
| App Insights, só Entra ID | telemetria com `credential=` da identidade |
| Identidades `id-back`, `id-front`, `id-migracoes` | o back usa `AZURE_CLIENT_ID` do `id-back` |
| SSO | app do Entra com Federated Identity Credential: `client_assertion` obtido por `token_para_troca()`, sem client secret |

### 3.1 Variáveis de ambiente que a infra entrega

`AMBIENTE=producao`, `NOME_DO_SERVICO`, `BANCO_URL` (sem senha), `BANCO_ECHO`,
`AZURE_CLIENT_ID`, `BLOB_URL`, `BLOB_CONTENEDOR`, `AUTH_MOCK=false`,
`SSO_LIGADO=true`, `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_REDIRECT_URI`
(`…/api/auth/callback`), `URL_DO_FRONT`, `ORIGENS_PERMITIDAS`, `SESSAO_SECRETA`,
`DOCS_PUBLICOS=false`, `LIMITE_DE_TAXA_LIGADO`, `PROXIES_CONFIAVEIS=2`,
`APPLICATIONINSIGHTS_CONNECTION_STRING`, `APPLICATIONINSIGHTS_AUTHENTICATION_STRING`.

`configuracao.py` lê **só** estas, mais as que têm padrão seguro. Uma
variável nova exige mudança no Terraform no mesmo ciclo, avisada no PR.

### 3.2 Os cinco ajustes do `ajustes/back/AJUSTES.md` da infra

O back-reputacional já tem os ajustes 1 a 3. Confira os cinco no repositório
novo, com teste:

1. **Postgres:** o token entra como senha no `do_connect`. Já existe em
   `banco/sessao.py`.
2. **Blob:** `BlobServiceClient(account_url=…, credential=credencial())`. Já
   existe.
3. **OIDC:** `client_assertion_type` + `client_assertion=token_para_troca()`
   quando não há segredo. Já existe. **Remova o caminho de `client_secret`**:
   aqui ele não deve nem ser possível.
4. **Conferência de subida:** em produção, exija `AZURE_CLIENT_ID` e **recuse**
   subir se aparecer qualquer `ENTRA_CLIENT_SECRET`.
5. **App Insights:** com `APPLICATIONINSIGHTS_AUTHENTICATION_STRING`, passe
   `credential=credencial()` ao `configure_azure_monitor`. O back-reputacional
   hoje usa só a connection string; sem este ajuste, a ingestão é recusada
   porque o recurso só aceita Entra ID.

## 4. Desenvolvimento local

- `docker compose up -d`: Postgres 17 (o mesmo da infra, não 18) com as
  migrations montadas em `docker-entrypoint-initdb.d`, e Azurite.
- `AUTH_MOCK=true`, `AUTH_MOCK_PERFIL=<codigo do papel>`.
- `python -m app.comandos.semear_desenvolvimento`: as contas de cada papel e um
  inventário pequeno, sintético.
- `carregar_inventario_inicial --arquivo …`, adiado: a carga
  real (`CARGA-INICIAL.md`).

## 5. Arquivos no Blob

Uma árvore só, achada pelo ativo:

```
ativos/<ativo_id>/evidencias/<pergunta_id>/<aaaa-mm-dd>-<arquivo_id>-<nome>
```

A evidência é o que o fornecedor entrega (contrato com SLA, relatório SOC 2,
ISO 27001) e responde às perguntas marcadas com "registre a evidência". O
download passa sempre pela API, nunca por link direto: a permissão é conferida
a cada pedido.

## 6. Observabilidade

Use o log estruturado do back-reputacional. Cada escrita de domínio registra
`evento` (`ativo_registrado`, `selo_aprovado`, `reclassificacao_decidida`,
`tecnologia_cadastrada`…), `ativo_id` e `usuario_id`. Nunca registre conteúdo
de resposta: ele pode conter dado pessoal.
