# Modelo de dados

O banco é o Postgres 17 da infra: `painel_tecnologia`, só com Entra ID. As
migrations são SQL puro em `app/banco/migrations/`. O ORM (`banco/tabelas_*.py`)
espelha o DDL, e `test_schema_bate_com_migration.py` confere os dois coluna por
coluna.

O DDL abaixo é o **desenho**. A migration real acrescenta `comment on` nas
colunas que carregam decisão, os índices das consultas e os `grant` para
`painel_app`.

## 0. Convenções

- Chave `uuid default gen_random_uuid()` nas entidades e `text` com código
  legível nos dicionários (`'produto_mercado'`, `'saas'`). Os códigos são os do
  protótipo, e o front já os usa.
- Toda entidade editável tem `versao int not null default 1` (versão otimista),
  `criado_em`, `criado_por`, `atualizado_em`.
- Situações fechadas são **tabela de dicionário com FK**, não `check`: o rótulo e
  a descrição vêm do banco para a tela.
- Nada se apaga com `delete` se já esteve em uso. Ativo se **desativa**
  (`situacao = 'desativado'`); tecnologia se **aposenta** (`ativa = false`).

## 1. Ordem das migrations

| Arquivo | Conteúdo | Etapa |
|---|---|---|
| `0001_extensoes_e_acesso.sql` | `pgcrypto`, `citext`, `pg_trgm`; `papel`, `usuario`, `usuario_escopo`, `acesso_log` | 0 |
| `0002_auditoria_de_acesso.sql` | `painel_auditoria`, `usuario_auditoria` e os gatilhos | 0 |
| `0003_papel_da_aplicacao.sql` | `painel_app` e os direitos de 0001 e 0002 | 0 |
| `0004_ultimo_administrador.sql` | `conceder_acesso`, com a proteção do último administrador | 0 |
| `0005_papeis_do_portal.sql` | os papéis de `PERFIS-E-PERMISSOES.md` | 0 |
| `0006_dicionarios.sql` | as tabelas da §2, com os valores | 1 |
| `0007_organizacao.sql` | `torre`, `n2`, `area`, `pessoa`, sem linhas | 1 |
| `0008_capabilities.sql` | `bloco_de_capability`, `funcao`, com as 103 funções (115 depois da 0043; editáveis pela aplicação desde a 0058, §4) | 1 |
| `0009_perguntas.sql` | `pergunta` (com as 48), `pergunta_dispensa`, `pergunta_variante` | 1 |
| `0010_ativo.sql` | `ativo`, `ativo_area`, `ativo_hospedagem`, `ativo_funcao`, `triagem` | 3 |
| `0011_historico.sql` | `ativo_auditoria`, `ativo_evento`, a função de gatilho e os gatilhos da 0010 | 3 |
| `0012_respostas_e_evidencias.sql` | `resposta`, `evidencia`, gatilho de `resposta` | 4 |
| `0013_direitos_de_resposta_e_evidencia.sql` | sem `delete` em `resposta`; `update` e `delete` em `evidencia` | 4 |
| `0014_dependencias.sql` | `dependencia`, `ativo_impacto_funcao`, `provedor_por_resposta`, gatilho de `dependencia` | 5 |
| `0015_catalogo.sql` | `tecnologia`, `ativo_tecnologia`, `excecao_de_tecnologia`, gatilho de `ativo_tecnologia` | 6 |
| `0016_qualidade.sql` | `divergencia_resolvida`, `selo_aprovacao`, `selo_quebra` | 7 |
| `0017_reclassificacao.sql` | `pedido_de_reclassificacao` | 8 |
| `0020_refinamento_das_perguntas.sql` | `pergunta.destino`, `restrita_a`, `aceita_evidencia`, `rotulo_do_complemento`; `resposta.complemento`; tipo `sim_nao`; dispensa por `quem` e `hospedagem`; a tabela §3.2 e as conversões de respostas | refinamento, PR 2 |
| `0021_produto_digital_em_uma_pergunta.sql` | produto digital em uma pergunta | refinamento, PR 4 |
| `0022_como_pedir_acesso_ou_suporte.sql` | `ativo.acesso_suporte_url` | refinamento, PR 5 |
| `0023_ajustes_da_analise_de_campos.sql` | tipo `numero`; t1 restrita; o9, o10, a6 e a7 no lugar de o6 e a5; retirada guarda `restrita_a`; conversão de o5 | análise dos campos |
| `0024_documentacao_anexada_e_faixas.sql` | i10 aceita evidência, sem link; faixas da o9 sem sobreposição; o10 depois da o9; o5 com espaço de milhar | análise dos campos |
| `0026_unidades_controladas_voltam_para_a_ficha.sql` | t1 volta para a ficha (`destino = ficha`, sem `restrita_a`): obrigatória na Intermediária da TO; t2 segue restrita (ajustes pós-teste, B1) |
| `0027_proposta_de_radar_sem_manter_no_estendido.sql` | propostas "manter" de versão só em estendido viram "evitar"; a legenda do Proibido diz o que de fato bloqueia (ajustes pós-teste, C2) |
| `0028_historico_da_tecnologia.sql` | `tecnologia_evento` (só select e insert): o que acontece com a tecnologia fora de um ativo, como a exclusão do catálogo (ajustes pós-teste, C3) |
| `0029_glossario_sem_codigos_do_levantamento.sql` | dois termos do glossário em linguagem comum, sem Q2, Q4, Q6, Q7 nem colchetes; os códigos das linhas ficam (ajustes pós-teste, D5) |
| `0030_identificadores_tecnicos.sql` | `tipo_de_identificador` (dicionário, 7 tipos com formato e exemplo), `ativo_identificador` (select, insert e delete; sem gatilho de auditoria) e a bandeira `papel.mantem_identificadores` (Arquitetura e Plataforma) (varreduras, V1) |
| `0031_sugestoes_da_varredura.sql` | origem `varredura` em `resposta` e `ativo_tecnologia`, com fonte e data; onde roda sugerido em `ativo`; `dependencia.a_confirmar`; `sugestao_descartada` e `sugestao_em_conflito` |
| `0032_uso_medido.sql` | `uso_do_ativo` (uso medido, com data e origem), com gatilho de auditoria |
| `0033_detalhes_da_varredura.sql` | `detalhe_da_varredura`: a fotografia dos objetos da varredura por ligação (D1) |
| `0034_importacao_da_varredura_pela_tela.sql` | `importacao_da_varredura` (select, insert e update; não se apaga) e a bandeira `papel.importa_varredura` (Plataforma) (U1) |
| `0038_reclassificacao_direta.sql` | `pedido_de_reclassificacao` aceita `arquivado` (com `decidido_em`, sem `decidido_por`); os pendentes são arquivados sem aplicar, com motivo e evento `reclassificacao_arquivada` no histórico | reclassificação direta |
| `0039_perfis_superusuario_comum_owner.sql` | papéis `superusuario` (todas as bandeiras) e `comum` (`le_inventario`); `papel_atribuicao_anterior` (o papel, o escopo e a concessão antigos de cada pessoa; select) e `pergunta_restricao_anterior` (o `restrita_a` antigo; select); `superusuario_inicial` (o e-mail do primeiro superusuário, gravado só pelo administrador do banco; o app não lê); quem tinha papel antigo passa a Comum e os antigos ficam inativos; perguntas restritas só do superusuário; funções `conceder_comum_ao_membro_do_grupo` e `promover_superusuario_inicial` (SECURITY DEFINER, de `painel_concessao`). Nada se apaga; reverte com `scripts/reverter_0039.sql` | perfis |

**Cada migration concede os próprios direitos e nenhuma é reeditada entre etapas.** O job
`caj-migracoes` aplica tudo com a conta administrativa (Entra) e no fim concede
`painel_app` ao principal do `id-back`. **Não crie `migracao_aplicada`**: ela é
do `scripts/migrar.py` da infra.

## 2. Dicionários (0006)

Todos têm a mesma forma: `codigo text primary key, rotulo text not null,
descricao text, ordem smallint not null, ativo boolean not null default true`,
mais as colunas próprias de cada um. Os valores estão em
`referencias/vocabularios.json`.

| Tabela | Valores | Colunas próprias |
|---|---|---|
| `natureza` | as 8 de `NAT` | `rotulo_curto` |
| `modelo_gestao` | `ti`, `compartilhada`, `fornecedor`, `isolada` | `rotulo_curto`, `fora_da_ti bool` (fornecedor, isolada) |
| `camada_arquitetura` | `front`, `app`, `integ`, `dados`, `to`, `infra`, `seg` | `subtitulo` |
| `hospedagem` | `saas`, `azure`, `onprem`, `ot`, `confirmar` | `subtitulo`, `e_pendencia bool` (confirmar) |
| `situacao_ativo` | `implementacao`, `em-uso`, `substituicao`, `desativado`, `confirmar` | `conta_na_base bool` (as três primeiras) |
| `criticidade` | Crítica, Alta, Média, Baixa | `faixa smallint` (0, 0, 1, 2) |
| `tolerancia_parada` | as 7 de `TOL_OPTS` | `horas int` |
| `profundidade` | `basica`, `intermediaria`, `profunda` | `nivel smallint` (0, 1, 2), `meses_do_selo smallint` (12, 12, 6; só dado desde a P89: o prazo do selo é 12 meses para todos), `tempo_estimado` |
| `tipo_tecnologia` | `produto`, `banco`, `so`, `runtime`, `framework`, `ot` | — |
| `radar` | `adotar`, `manter`, `evitar`, `proibido` | `gravidade smallint` |
| `termo_de_tecnologia` | os 24 termos genéricos (§1 das regras) | — |
| `palavra_de_ativo` | as palavras que tiram a suspeita de tecnologia | — |
| `termo_do_glossario` | `GLOSSARIO` | `termo`, `definicao` |

## 3. Organização (0007)

Torres, N2, áreas e pessoas começam vazios e são cadastrados pela tela de organização.

```sql
create table torre (id text primary key, nome text not null, lider text, ativo boolean not null default true);
create table n2    (id text primary key, torre_id text not null references torre(id), nome text not null, owner text);
create table area  (id uuid primary key default gen_random_uuid(), nome citext not null unique, sinonimos text[] not null default '{}');

-- Quem responde por ativos. NÃO é o usuário: muitos responsáveis nunca vão
-- entrar no portal, e o inventário precisa deles assim mesmo. Quando a pessoa
-- entra pelo SSO, `usuario_id` se liga pelo e-mail, e é isso que a deixa aprovar
-- o selo das fichas dela.
create table pessoa (
  id uuid primary key default gen_random_uuid(),
  nome text not null,
  email citext unique,
  usuario_id uuid unique references usuario(id),
  criado_em timestamptz not null default now()
);
```

## 4. Capabilities (0008)

```sql
create table bloco_de_capability (id text primary key, nome text not null, area text, ordem smallint not null);
create table funcao (id text primary key,               -- 'P001'
                     bloco_id text not null references bloco_de_capability(id),
                     grupo text, nome text not null, ordem smallint not null);
```

A carga vem de `referencias/mapa-de-capabilities.json`: 8 blocos, 24 grupos
(sub-áreas, em `funcao.grupo`) e 103 funções. Os "32 botões" que o QA contou
são os blocos e sub-áreas clicáveis da tela. A 0043 levou o mapa a 9 blocos e 115 funções
(o bloco `tecnicas`, com `T001` a `T012`).

**0058 (Mapa de funções editável, CA-410 a CA-414):** o mapa passa a se editar na aplicação
(aba "Mapa de funções" da Organização): o bloco é a **divisão** e a função, a **subdivisão**.
As duas tabelas ganham `versao int` (versão otimista), `atualizado_em timestamptz` e
`nome_normalizado text not null`, que a aplicação preenche com a regra de
`dominio/nome_do_ativo.nome_normalizado` (a mesma da planilha). A 0058 repete a regra em SQL
(`mapa_nome_normalizado`, sem `execute` para `public`, só para `painel_app`) para as linhas de
hoje e num gatilho `before insert or update of nome` que preenche a coluna quando a linha
chega sem ela (a carga da 0043) ou quando só o nome muda. Índices únicos:
`bloco_de_capability_nome_unico (nome_normalizado)` e `funcao_nome_unico_na_divisao
(bloco_id, nome_normalizado)`. A aplicação vai além do índice: nome novo ou renomeado de
função não repete o de nenhuma outra do mapa. O índice não é global porque a carga já repete
"Controle de execução" em `operacao` (P075) e `campo` (P082) (P143). `painel_app` ganha
`insert, update, delete` nas duas; a chave estrangeira de `funcao`, `ativo_funcao` e
`ativo_impacto_funcao` barra apagar o que está em uso.

Toda escrita no mapa toma primeiro a trava consultiva `hashtext('mapa_de_funcoes')`; depois,
os ativos; por último, a caixa. Id nunca se reaproveita: a função nova é `P` + o próximo
número de `funcao_numero_seq` (começa depois do maior `P` da carga; `usage` para
`painel_app`), e a divisão nova é o código do nome (com `-2`, `-3`), pulando o que já é id,
`area` ou está em `codigo_retirado (nivel, id, retirado_em)`, onde a exclusão guarda o id
(`select, insert` para `painel_app`). A `area` da divisão nova é o próprio id.

## 5. O ativo (0010)

```sql
create table ativo (
  id                     uuid primary key default gen_random_uuid(),
  codigo                 text not null unique,            -- slug estável ('sap-s-4-hana'); a carga usa o id do protótipo
  nome                   text not null check (length(nome) between 2 and 200),
  nome_normalizado       text not null,                   -- preenchido pela aplicação com a regra única de normalização
  instancia_propria      boolean not null default false,
  descricao              text not null check (length(descricao) >= 5),
  tipo                   text not null default 'sistema',
  situacao               text not null references situacao_ativo(codigo),
  torre_id               text references torre(id),
  n2_id                  text references n2(id),
  responsavel_tecnico_id uuid references pessoa(id),
  responsavel_negocio_id uuid references pessoa(id),
  cmdb_codigo            text,
  criticidade            text references criticidade(codigo),
  criticidade_origem     text,                            -- 'Inventário' | 'Q2' | 'Plataforma'
  tolerancia             text references tolerancia_parada(codigo),
  tolerancia_origem      text,
  camada_arquitetura     text references camada_arquitetura(codigo),
  hospedagem_confirmada  boolean not null default false,
  funcoes_confirmadas    boolean not null default false,

  -- classificação: só o registro, a fila e a reclassificação aprovada escrevem aqui
  natureza               text references natureza(codigo),
  natureza_confirmada    boolean not null default false,
  pai_id                 uuid references ativo(id),       -- módulo / extensão
  subtipo_extensao       text check (subtipo_extensao in ('terceiro','aegea')),
  parte_de_id            uuid references ativo(id),       -- desenvolvida que é parte de outra desenvolvida
  produto_digital        boolean not null default false,
  respostas_do_registro  jsonb not null default '{}',     -- quem, dentro, quemDentro, campo, uso, fornecedor, pai, prod{}
  modelo_gestao          text references modelo_gestao(codigo),
  gestao_confirmada      boolean not null default false,
  profundidade           text references profundidade(codigo),
  classificacao_origem   text check (classificacao_origem in ('registro','carga','fila','reclassificada')),

  respostas_q2           jsonb not null default '{}',     -- o questionário legado, só leitura, vindo da carga
  versao                 int not null default 1,
  criado_por             uuid references usuario(id),
  criado_em              timestamptz not null default now(),
  atualizado_em          timestamptz not null default now(),

  constraint pai_so_para_modulo_e_extensao check (pai_id is null or natureza in ('modulo','extensao')),
  constraint subtipo_so_para_extensao     check (subtipo_extensao is null or natureza = 'extensao')
);
create unique index ativo_nome_unico on ativo (nome_normalizado);
create index ativo_nome_trgm on ativo using gin (nome gin_trgm_ops);
create index ativo_fila on ativo (situacao) where natureza is null or modelo_gestao is null;

create table ativo_area       (ativo_id uuid references ativo(id) on delete cascade, area_id uuid references area(id), principal boolean not null default false, primary key (ativo_id, area_id));
create table ativo_hospedagem (ativo_id uuid references ativo(id) on delete cascade, hospedagem text references hospedagem(codigo), primary key (ativo_id, hospedagem));
create table ativo_funcao     (ativo_id uuid references ativo(id) on delete cascade, funcao_id text references funcao(id), primary key (ativo_id, funcao_id));

create table triagem (
  id            uuid primary key default gen_random_uuid(),
  ativo_id      uuid not null references ativo(id),
  respostas     text[] not null check (array_length(respostas,1) = 4),  -- 'sim' | 'nao' | 'nao_sei'
  origens       text[] not null check (array_length(origens,1) = 4),    -- 'declarada' | 'confirmada' | 'padrao' | 'alterada'
  profundidade  text not null references profundidade(codigo),
  respondida_por uuid references usuario(id),
  respondida_em timestamptz not null default now(),
  vigente       boolean not null default true
);
create unique index triagem_uma_vigente on triagem (ativo_id) where vigente;
```

**Por que `nome_normalizado` vem da aplicação e não de coluna gerada:**
`unaccent` não está na lista de extensões liberadas pela infra, e a regra de
normalização precisa ser a mesma do domínio (`dominio/nome_do_ativo.py`). O
índice único garante a recusa do duplicado também sob concorrência.

## 6. Perguntas (0009), respostas e evidências (0012)

```sql
create table pergunta (
  id                 text primary key,                -- 'd1', 'o3', 's4'
  camada             smallint not null check (camada between 2 and 5),
  secao              text not null,                   -- 'dep', 'donos', 'impacto', 'dados'
  texto              text not null,
  nivel              text not null references profundidade(codigo) check (nivel in ('intermediaria','profunda')),
  opcional_na_basica boolean not null default false,  -- d1, d2, d3
  tipo_resposta      text not null check (tipo_resposta in ('texto','opcoes','mes','dependencias','sim_nao','numero')),
  tipo_dependencia   text,                            -- dados | infra | impacto | fluxos
  opcoes             jsonb,                           -- sim_nao: ["Sim","Não"] (+ "Responsabilidade do fornecedor (SaaS)" na i6)
  dica               text,
  exemplo            text,
  so_para_naturezas  text[],                          -- inclui as pseudonaturezas ext_aegea, ext_terceiro, produto
  ordem              smallint not null,
  destino            text not null default 'ficha' check (destino in ('ficha','restrita','retirada')),  -- 0020
  restrita_a         text[],                          -- códigos de papel; preenchido só na restrita (0020)
  aceita_evidencia   boolean not null default false,  -- o3, o4, o8, i4, i5, i11 (0020)
  rotulo_do_complemento text,                         -- "Qual?" (d5) (0020); a i10 perdeu o link na 0024
  -- 0023: a retirada pode guardar a restrição que tinha (histórico e evidências seguem restritos)
constraint restrita_diz_a_quem check (case destino when 'restrita' then restrita_a is not null
                                                when 'ficha' then restrita_a is null else true end)
);
create table pergunta_dispensa (
  pergunta_id text references pergunta(id),
  por         text not null check (por in ('natureza','gestao','quem','hospedagem')),  -- quem e hospedagem: 0020
  codigo      text not null,
  motivo      text not null,
  primary key (pergunta_id, por, codigo)
);
create table pergunta_variante (
  pergunta_id text references pergunta(id),
  por         text not null check (por in ('natureza','gestao')),
  codigo      text not null,
  texto       text,
  dica        text,
  primary key (pergunta_id, por, codigo)
);

create table resposta (
  ativo_id      uuid not null references ativo(id),
  pergunta_id   text not null,                      -- id de `pergunta`, ou um campo de Camada 1 sem coluna própria ('a3')
  valor         jsonb not null,                     -- texto, opção, 'aaaa-mm', ou lista estruturada (d1..d4)
  nao_sei       boolean not null default false,
  origem        text not null check (origem in ('declarada','derivada','carga')),
  derivada_de   text check (derivada_de in ('registro','onde_roda')),
  respondida_por uuid references usuario(id),
  respondida_em timestamptz not null default now(),
  versao        int not null default 1,
  complemento   text,                               -- texto do Sim (qual indicador, o link); 0020
  primary key (ativo_id, pergunta_id),
  constraint derivada_tem_fonte check ((origem = 'derivada') = (derivada_de is not null))
);

create table evidencia (
  id          uuid primary key default gen_random_uuid(),
  ativo_id    uuid not null references ativo(id),
  pergunta_id text not null,
  nome        text not null,
  caminho_blob text not null unique,
  tamanho     bigint not null,
  tipo_mime   text not null,
  enviada_por uuid references usuario(id),
  enviada_em  timestamptz not null default now()
);
```

`pergunta` é **estrutura do modelo**: muda por migration, não pela tela.
O seed sai de `referencias/perguntas.json`. As perguntas que o v54 removeu
(`a1`, `m1`, `i3`) **não** entram.

**Destino** (0020, README de refinamento de campos, PR 2): `ficha` é pergunta da
ficha; `restrita` sai da ficha e só aparece, para ler e gravar, aos papéis de
`restrita_a` (o back confere: 403); `retirada` não se pergunta nem se mostra. Nos
dois casos a resposta já gravada **fica** no banco e no histórico, e não conta em
completude nem em pendência. Nenhuma linha de `pergunta` é apagada: a resposta
antiga continua apontando para ela.

## 7. Dependências (0014)

Sem carga, a tabela `dependencia` começa vazia. Se o ativo provedor de `provedor_por_resposta` não existir, a resposta é gravada e a ligação não é criada.

```sql
create table dependencia (
  id          uuid primary key default gen_random_uuid(),
  origem_id   uuid not null references ativo(id),
  destino_id  uuid references ativo(id),
  destino_externo text,                         -- sistema fora do inventário, só nome
  sentido_externo text check (sentido_externo in ('recebe','envia')),  -- só em externo: o ativo recebe dele ou envia para ele
  tipo        text not null check (tipo in ('dados','infra','para')),
  grau        text check (grau in ('para','degrada')),
  fluxo       text check (fluxo in ('negocio','identidade','logs','arquivos')),
  meio        text, frequencia text, mantido_por text,   -- d4
  situacao    text not null default 'ativa' check (situacao in ('ativa','planejada')),
  observacao  text,
  fonte       text not null,                    -- 'ficha:d1' | 'resposta:a3' | 'resposta:s4' | 'carga'
  declarada_no_ativo uuid not null references ativo(id),
  criado_por  uuid references usuario(id),
  criado_em   timestamptz not null default now(),
  constraint um_destino check ((destino_id is null) <> (destino_externo is null)),
  constraint sem_laco   check (destino_id is null or destino_id <> origem_id),
  constraint grau_so_em_para check (grau is null or tipo = 'para')
);
create unique index dependencia_unica on dependencia (origem_id, coalesce(destino_id::text, destino_externo), tipo, coalesce(sentido_externo, ''));

create table ativo_impacto_funcao (ativo_id uuid references ativo(id), funcao_id text references funcao(id),
                                   grau text not null check (grau in ('para','degrada')), primary key (ativo_id, funcao_id));

-- 'a3' = 'Power Automate' → microsoft-power-platform; 's4' = SSO Entra → microsoft-entraid
create table provedor_por_resposta (pergunta_id text, valor text, provedor_codigo text not null, observacao text not null,
                                    primary key (pergunta_id, valor));
```

## 8. Catálogo (0015)

```sql
create table tecnologia (
  id                    uuid primary key default gen_random_uuid(),
  tipo                  text not null references tipo_tecnologia(codigo),
  fabricante            text,
  produto               text not null,
  versao                text not null,
  chave_normalizada     text not null unique,   -- produto + versão normalizados (§11.1 das regras)
  fim_suporte_padrao    date,
  fim_suporte_estendido date,
  fonte_da_data         text not null check (length(trim(fonte_da_data)) > 0),
  radar                 text references radar(codigo),
  radar_fonte           text,
  radar_decidido_em     timestamptz,
  ativa                 boolean not null default true,
  versao_registro       int not null default 1,
  cadastrada_por        uuid references usuario(id),
  cadastrada_em         timestamptz not null default now(),
  constraint estendido_depois_do_padrao check (fim_suporte_estendido is null or fim_suporte_padrao is null or fim_suporte_estendido >= fim_suporte_padrao)
);
create table ativo_tecnologia (
  ativo_id uuid references ativo(id), tecnologia_id uuid references tecnologia(id),
  origem text not null check (origem in ('pessoa','proposta','exemplo','carga')),
  ligada_por uuid references usuario(id), ligada_em timestamptz not null default now(),
  primary key (ativo_id, tecnologia_id)
);
create table excecao_de_tecnologia (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id), tecnologia_id uuid not null references tecnologia(id),
  valida_ate date not null, justificativa text not null check (length(trim(justificativa)) >= 10),
  aceita_por uuid not null references usuario(id), aceita_em timestamptz not null default now(),
  revogada_em timestamptz
);
```

O nome da coluna de versão otimista do catálogo é `versao_registro`, porque
`versao` é a versão do software.

## 9. Qualidade (0016), reclassificação (0017) e histórico (0011)

```sql
create table divergencia_resolvida (
  ativo_id uuid references ativo(id), divergencia_id text, assinatura text not null,
  justificativa text, via text not null check (via in ('justificativa','correcao','reclassificacao')),
  pedido_id uuid, resolvida_por uuid references usuario(id), resolvida_em timestamptz not null default now(),
  primary key (ativo_id, divergencia_id, assinatura)
);

create table selo_aprovacao (
  id uuid primary key default gen_random_uuid(), ativo_id uuid not null references ativo(id),
  profundidade text not null references profundidade(codigo),
  aprovado_por uuid not null references usuario(id), papel_do_aprovador text not null,  -- 'Owner' | 'plataforma' (superusuário que não é o Owner); antes da OWN-1, 'responsável técnico' | 'responsável de negócio'
  aprovado_em timestamptz not null default now()
);
create table selo_quebra (
  id bigserial primary key, ativo_id uuid not null references ativo(id),
  motivo text not null, ocorrida_em timestamptz not null default now(), por uuid references usuario(id)
);
create index selo_quebra_ativo on selo_quebra (ativo_id, ocorrida_em desc);

create table pedido_de_reclassificacao (
  id uuid primary key default gen_random_uuid(), ativo_id uuid not null references ativo(id),
  respostas_do_registro jsonb not null, natureza text references natureza(codigo), pai_id uuid references ativo(id),
  subtipo_extensao text, parte_de_id uuid references ativo(id),
  modelo_gestao text not null references modelo_gestao(codigo),
  triagem text[] not null, profundidade text not null references profundidade(codigo), areas uuid[] not null,
  justificativa text not null check (length(trim(justificativa)) >= 10),
  divergencia_id text, divergencia_assinatura text,  -- a divergência que motivou o pedido
  situacao text not null default 'pendente' check (situacao in ('pendente','aprovado','recusado','arquivado')),  -- 0038
  pedido_por uuid not null references usuario(id), pedido_em timestamptz not null default now(),
  decidido_por uuid references usuario(id), decidido_em timestamptz, motivo_da_decisao text,
  constraint decisao_completa check ((situacao = 'pendente') = (decidido_em is null) and (situacao in ('pendente','arquivado')) = (decidido_por is null))
);
create unique index um_pedido_pendente on pedido_de_reclassificacao (ativo_id) where situacao = 'pendente';

-- Trilha por gatilho, no molde de `interacao_auditoria` do back-reputacional
-- (0005 de lá): `registrar_alteracao()` security definer, autor por
-- `current_setting('painel.usuario_id', true)`, `origem = session_user`.
create table ativo_auditoria (
  id bigserial primary key, ativo_id uuid not null, tabela text not null, campo text not null,
  valor_anterior text, valor_novo text, usuario_id uuid, origem text, ocorrido_em timestamptz not null default now()
);
-- gatilhos em: ativo, ativo_area, ativo_hospedagem, ativo_funcao, triagem, resposta, dependencia, ativo_tecnologia

create table ativo_evento (
  id bigserial primary key, ativo_id uuid not null references ativo(id),
  tipo text not null,          -- 'registrado' | 'selo_aprovado' | 'selo_quebrado' | 'reclassificacao_feita' | 'reclassificacao_arquivada' | ... 
  texto text not null,         -- frase de gente, sem HTML
  dados jsonb not null default '{}', por uuid references usuario(id), ocorrido_em timestamptz not null default now()
);
```

**Direitos (cada migration concede os seus):** `painel_app` tem `select, insert, update` em tudo,
`delete` só em:

- `ativo_area`, `ativo_hospedagem`, `ativo_funcao`;
- `dependencia` (ligação desfeita);
- `ativo_tecnologia`;
- `ativo_impacto_funcao`;
- `evidencia`.

Nas trilhas (`ativo_auditoria`, `usuario_auditoria`), `painel_app` só tem
`select`. `ativo_evento` aceita `insert`, mas nunca `update` nem `delete`.

## 10. O que a tela recebe, e de onde vem

| A tela mostra | Fonte |
|---|---|
| natureza, gestão, profundidade, pai | colunas de `ativo` |
| triagem e origem de cada resposta | `triagem` vigente |
| respostas e "preenchida a partir de…" | `resposta.origem` / `derivada_de` |
| pendências, completude, perguntas dispensadas | **calculado** (`dominio/perguntas.py`, `completude.py`) |
| divergências abertas | **calculado** − `divergencia_resolvida` |
| estado e motivos do selo | **calculado** sobre `selo_aprovacao` + `selo_quebra` + catálogo + exceções |
| situação de suporte | **calculado** sobre as datas de `tecnologia` |
| histórico | `ativo_evento` ∪ `ativo_auditoria` |

### Identificadores técnicos (0030, varreduras V1)

```sql
tipo_de_identificador (codigo pk, rotulo, formato, exemplo, ordem)      -- dicionário; só select
ativo_identificador (
  id uuid pk, ativo_id → ativo, tipo → tipo_de_identificador,
  valor text not null,                -- como a pessoa informou, sem espaços nas pontas
  valor_normalizado text not null,    -- trim + minúsculas: é a chave de comparação
  observacao text, criado_por → usuario, criado_em,
  unique (ativo_id, tipo, valor_normalizado)
)                                      -- select, insert e delete; SEM gatilho de auditoria
papel.mantem_identificadores boolean   -- Arquitetura e Plataforma
```

### Sugestão da varredura (0031, varreduras V2)

```sql
resposta.origem in (declarada, derivada, carga, varredura)         -- check resposta_origem_valida
resposta.varredura_fonte (entra|azure|databricks|illumio), varredura_em date, varredura_evidencia
  -- varredura_tem_fonte: origem = varredura ⇔ fonte e data preenchidas
ativo_tecnologia.origem in (pessoa, proposta, exemplo, carga, varredura)
ativo_tecnologia.varredura_fonte, varredura_em                     -- mesmo check de fonte e data
ativo.hospedagem_varredura_fonte, hospedagem_varredura_em          -- onde roda sugerido
dependencia.a_confirmar boolean, varredura_em, varredura_evidencia
  -- a_confirmar_so_da_varredura: a_confirmar ⇒ fonte like 'varredura:%'
sugestao_descartada (ativo_id, alvo, valor_normalizado pk, fonte, descartada_por, descartada_em)
  -- select e insert: o que se descartou não volta
sugestao_em_conflito (ativo_id, alvo pk, valor, fonte, coletado_em, evidencia, registrado_em)
  -- select, insert e update; a sugestão que diverge da ficha, para a divergência (P54)
```

### Uso medido (0032, varreduras V3)

```sql
uso_do_ativo (
  ativo_id pk → ativo, pessoas_que_usam int ≥ 0, acessos_30d int ≥ 0, sem_uso_90d boolean,
  medido_em date, origem (declarada|varredura), fonte (entra|azure|databricks|illumio),
  versao, atualizado_por → usuario, atualizado_em,
  -- fonte_so_da_varredura: origem = varredura ⇔ fonte preenchida
  -- uso_coerente: sem uso há 90 dias ⇒ sem acessos no mês
)                                      -- select, insert e update; gatilho de auditoria
```

### Detalhes da varredura (0033, D1)

```sql
detalhe_da_varredura (
  id uuid pk, ativo_id → ativo, outro_id → ativo (a outra ponta), fonte (databricks),
  coletado_em date, ligacao (3 a 200), objeto (catalogo|schema|conexao|pipeline|job|volume|tabela|view),
  schema_pai, nome (1 a 500), ambiente (prd|qas|dev), atualizado_ou_executado_em date,
  execucoes_90d, ultimo_resultado, acessos_90d, pessoas_90d, servicos_90d (inteiros ≥ 0),
  detalhe (até 300), importado_em,
  sentido (leitura|escrita|leitura_e_escrita, nulo; 0063, etapa 2),
  unique (ativo_id, fonte, ligacao, objeto, nome)
)                                      -- select, insert e delete: a importação apaga e insere
index (ativo_id, fonte, ligacao), index (outro_id, fonte), index (ativo_id, fonte, sentido)
```

### Importação da varredura pela tela (0034, U1)

```sql
importacao_da_varredura (
  id uuid pk, tipo (sugestoes|detalhes), nome_do_arquivo (1 a 255), sha256 (64 hex), tamanho > 0,
  linhas >= 0, situacao (simulada|aplicada), resumo_da_simulacao jsonb, relatorio_da_simulacao bytea,
  resumo_da_aplicacao jsonb, relatorio_da_aplicacao bytea, simulada_por → usuario, simulada_em,
  aplicada_por → usuario, aplicada_em,
  check: aplicada ⇔ aplicada_por, aplicada_em, resumo e relatório da aplicação preenchidos
)                                      -- select, insert e update: o histórico não se apaga
index (simulada_em desc)
papel.importa_varredura boolean        -- só a Plataforma
```

## 11. Inventário de Agentes de IA (0040, 0041)

O desenho está em `inventario-ia/04-modelo-de-dados.md` e o DDL de referência em
`inventario-ia/banco/schema.sql` e `visoes.sql`. A migration `0040_inventario_de_agentes_de_ia.sql`
(etapa IA-1) segue as convenções desta página, com as diferenças de `PENDENCIAS.md`. A 0041 (IA-3)
acrescenta o motivo de recusa `arquivo_ilegivel` ao `check` de `ia_importacao.motivo_rejeicao`
(IA-D18):

- sem schema `inv_ia`: as doze tabelas e as três visões ficam em `public`, com o prefixo `ia_`
  (IA-V1); o ORM fica em `banco/tabelas_inventario_ia.py`;
- `painel_app` lê tudo e insere em todas as tabelas (as visões são só leitura); `delete` só nas tabelas de carga (carga que
  falhou, importação rejeitada ou cancelada, retenção). O registro da importação não se apaga
  (IA-V9): o `update` vale só nas colunas de estado, e o arquivo, o hash e quem enviou ficam como
  entraram. A governança tem `update` em tudo menos na `chave_item`. `ia_agente_evento` é trilha,
  só `select` e `insert`. As sequences só com `usage`;
- `ia_importacao` tem os checks do importador da varredura: nome de 1 a 255 caracteres, tamanho
  positivo, contagens não negativas e `sha256` em hexadecimal minúsculo (como `hexdigest()`);
- `ia_agente_governanca` ganha `versao` (IA-V6);
- quem enviou, definiu, marcou ou registrou é a conta do portal (`uuid` em `usuario`), não o
  e-mail (IA-V14);
- os limites da visão `ia_item` vêm de `ia_limite(codigo, padrao)`, que lê
  `inventario_ia.<codigo>` da transação e cai no padrão do pacote (IA-V8);
- nenhuma visão traz `instrucoes`, só `tem_instrucoes` (IA-D3); a coluna fica na tabela de carga;
- `la_sem_uso_antigo` usa os 91 dias do pacote, fixos: o limite de dias parado não o move;
- uma classificação por item em `ia_item`: com duas para o mesmo `title_id` ou id de consumo, vale
  a de menor `agent_id_canonico`, para o item e os créditos não se repetirem (R6);
- as bandeiras `papel.governa_agentes_ia` e `papel.importa_agentes_ia`, verdadeiras só no
  superusuário (`PERFIS-E-PERMISSOES.md` §7).

Pronto quando `ia_item`, com as fixtures carregadas, é igual ao `inventario_lista` de
`tests/fixtures/inventario_ia/esperado.json` (11 itens).
