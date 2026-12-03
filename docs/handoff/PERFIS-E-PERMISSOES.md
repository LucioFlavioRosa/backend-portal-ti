# Perfis e permissões

O QA do protótipo terminou com **uma** falha, e ela era esperada (cenário I8):
"não há login nem perfis: qualquer pessoa aprova selo, reclassificação e muda
datas". Fechar essa falha é o principal ganho do back.

## 1. Como funciona (mecanismo herdado do back-reputacional)

- **Autenticação:** SSO do Entra ID (OIDC). Não há senha local. O usuário é
  provisionado no primeiro login (`provisionar_usuario`), **sem papel**.
- **Autorização:** papel e escopo vêm do **banco**, nunca do cookie nem de claim
  de grupo. Usuário sem papel não entra (`acesso_log.resultado =
  'negado_sem_papel'`). Convidado externo tem prazo obrigatório.
- **Bandeiras, não nomes:** `dominio/politica.py` lê só as bandeiras do papel.
  Um papel novo é um `insert`, sem mudar código.
- **Cache de 5 minutos** da autorização, com as duas exceções de lá: prazo vale
  na hora, e revogação pela tela vale no ato.
- **CSRF** por dupla submissão (`X-CSRF-Token`, obtido em `/api/eu`).
- **Escopo:** `usuario_escopo(dimensao = 'torre', valor = torre.id)` restringe a
  **escrita** às fichas da torre. A **leitura** do inventário é aberta a todo
  papel do portal, porque o Impacto e o Mapa precisam do grafo inteiro. Se a
  Aegea quiser leitura restrita, ver `PENDENCIAS.md`.

## 2. As bandeiras de `papel`

| Bandeira | Libera |
|---|---|
| `le_inventario` | todas as telas de leitura, fichas, Impacto, Avaliação, Catálogo |
| `registra_ativo` | registrar ativo novo; reclassificar (com a edição da ficha) |
| `edita_ficha_propria` | editar a Camada 1 e as respostas dos ativos em que a pessoa é responsável técnica ou de negócio |
| `edita_ficha_da_torre` | editar qualquer ficha das torres do escopo |
| `edita_qualquer_ficha` | editar qualquer ficha |
| `define_responsaveis` | trocar responsável técnico e de negócio, torre e N2 |
| `classifica_fila` | concluir a classificação de ativo da fila |
| `decide_reclassificacao` | ver todos os pedidos de reclassificação antigos (não há mais decisão) |
| `aprova_selo_de_qualquer_ficha` | aprovar o selo sem ser o aprovador (contingência) |
| `certifica_ficha` | aprovar o selo sendo o aprovador do ativo. Vale para todos, menos `levantamento` |
| `cadastra_tecnologia` | cadastrar e editar versão e datas no catálogo |
| `define_radar` | mudar o radar |
| `aceita_excecao` | aceitar exceção (risco aceito) |
| `resolve_divergencia` | resolver divergência com justificativa nas fichas que pode editar (as correções seguem a regra de edição) |
| `administra_acessos` | `/api/acessos*` |
| `administra_dicionarios` | organização (torres, N2, áreas, pessoas) e vocabulários abertos |
| `mantem_identificadores` | ver e editar os identificadores técnicos dos ativos e baixar o mapa (varreduras, V1). **Sem recorte de torre** |
| `importa_varredura` | subir, simular e aplicar os CSVs da varredura pela tela e ver o histórico (U1). Só a Plataforma (0034) |

**O selo tem uma regra própria, que não é bandeira:** aprova quem é o
**aprovador** daquele ativo, ou seja, a pessoa ligada a `responsavel_tecnico_id`
(ou a `responsavel_negocio_id` nos geridos fora da TI) com `pessoa.usuario_id =
usuário logado`. A exceção é quem tem `aprova_selo_de_qualquer_ficha`. A regra
mora em `dominio/politica.py`, porque depende de dado do agregado.

## 3. Papéis semeados (0005)

| Código | Para quem | Bandeiras |
|---|---|---|
| `leitura` | qualquer pessoa da TI ou do negócio que consulta | `le_inventario` |
| `responsavel` | responsáveis técnicos e de negócio | `le_inventario`, `registra_ativo`, `edita_ficha_propria`, `resolve_divergencia` |
| `gestor_torre` | líderes de torre e owners de N2 | as de `responsavel` + `edita_ficha_da_torre`, `define_responsaveis` (com escopo de torre) |
| `levantamento` | a equipe da Peers durante o levantamento | as de `responsavel` + `edita_qualquer_ficha`, `classifica_fila`, `define_responsaveis`. **Sem** selo e sem decisão de reclassificação: quem levanta não certifica o próprio levantamento |
| `arquitetura` | Arquitetura de TI | `le_inventario`, `decide_reclassificacao`, `define_radar`, `aceita_excecao`, `classifica_fila`, `mantem_identificadores` (0030) |
| `catalogo` | quem mantém o catálogo de tecnologias | `le_inventario`, `cadastra_tecnologia` |
| `plataforma` | administradores do portal | todas |

## 4. Separação de funções que o desenho garante

- A reclassificação vale na hora para quem edita o ativo e tem `registra_ativo`:
  não há pedido nem decisão. O histórico guarda quem mudou, quando, antes e depois.
- Quem **levanta** (papel `levantamento`) não aprova selo.
- O **radar** e a **exceção** são da Arquitetura; a **data** é de quem mantém o
  catálogo. Mudar a data que derruba o selo de outros ativos é auditado.

## 5. Matriz de rotas

Rota por rota, a permissão está na coluna "Quem" de `API.md`. Todo teste de rota
cobre três casos:

1. papel que pode;
2. papel que não pode (403 com mensagem acionável para quem é da casa);
3. fora do escopo de torre (403 na escrita, 200 na leitura).

## 6. O primeiro administrador

Igual ao back-reputacional (`docs/SEGURANCA.md` §10 de lá): o primeiro login
cria o usuário sem papel. O papel `plataforma` é concedido por um `update`
manual, documentado em `docs/DEPLOY.md`. A 0004 impede revogar o último
administrador.


## Leitura para quem chega (README de refinamento de campos, PR 7)

Quem entra pela primeira vez sendo **membro do grupo do Entra do portal (`ENTRA_GRUPO_ID`) e não externo** recebe o papel **Leitura**, com leitura em todas as torres. Convidado B2B e pessoa externa (claim `acct` = 1 ou `#EXT#` no UPN) continuam nascendo sem papel, à espera de quem administra acessos. A regra só preenche o vazio: não troca papel já concedido nem reativa conta desativada, e vale também para quem foi pré-cadastrado sem papel. Precisa que o app registrado no Entra emita a claim `groups` no `id_token` (item de infraestrutura).
