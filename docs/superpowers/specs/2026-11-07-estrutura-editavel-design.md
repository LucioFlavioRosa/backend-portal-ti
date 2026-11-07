# Estrutura editável no Tech for Business

Aprovado em conversa em 07/11/2026. Muda o organograma do Tech for Business
(visão `org`) e o cadastro de torres e N2.

## Objetivo

O organograma do Tech for Business passa a ser editado na própria página. Só a
caixa do líder é fixa; as demais se criam, renomeiam, reordenam e removem, e
cada edição aparece na página na hora, para todos.

## Decisões do dono do produto

1. **Onde edita:** na própria página, num modo "Editar estrutura", para quem tem
   `administra_dicionarios`. A tela de Torres e N2 da Administração passa a
   apontar para lá.
2. **Business partners:** são a coluna da direita. Formam um grupo único, sem
   líder, ligado direto ao líder. Cada BP é uma caixa (pessoa + área de negócio)
   e pode ter sistemas, como no protótipo v55 (`ORG.torres[].bp`).
3. **Líder:** a caixa existe sempre, no topo, e não se remove nem se move. Nome
   e cargo vêm do cadastro e são editáveis. Nenhum nome real entra no código,
   nos testes ou nos documentos: o repositório do back é público.
4. **Remover:** só caixa vazia. Com sistemas, equipes embaixo ou acesso
   concedido por ela, a remoção é recusada com a contagem.

## Modelo

| Nível | Hoje | Passa a ter |
|---|---|---|
| Líder | não existe | tabela `lider_da_ti`, de uma linha só: `nome`, `cargo`, `versao` |
| Área | `torre` (`nome`, `lider`) | `ordem`, `business_partners` |
| Equipe / BP | `n2` (`nome`, `owner`) | `ordem` |

- O grupo de BPs é uma `torre` com `business_partners = true`, no máximo uma
  (índice único parcial). Nasce na primeira vez que alguém cria um BP, com o
  nome "Business Partners", e não se renomeia nem se remove pela tela.
- O banco continua nascendo sem dado: nem o líder, nem o grupo de BPs são
  semeados. Sem líder cadastrado, a caixa do topo convida a cadastrar.
- `ordem` é inteira; uma caixa nova entra no fim. Empate ordena pelo nome.
- O escopo de acesso por torre, os filtros e a ligação do ativo com torre e N2
  continuam iguais: área é torre, equipe e BP são N2.

## API

Todas com `administra_dicionarios`, como o resto da organização.

| Método | Rota | O que faz |
|---|---|---|
| PUT | `/api/organizacao/lider` | `{nome, cargo, versao}`; `versao` 0 quando ainda não há líder. 409 em versão desatualizada |
| POST | `/api/organizacao/business-partners` | `{nome, owner}`: cria o BP, e o grupo se ainda não existe. Devolve o N2 |
| POST | `/api/organizacao/torres/{id}/mover` | `{direcao: "anterior" \| "seguinte"}`: troca de lugar com a vizinha. Na ponta, não faz nada |
| POST | `/api/organizacao/n2/{id}/mover` | o mesmo, dentro da torre |
| DELETE | `/api/organizacao/torres/{id}` | remove a torre vazia. 409 com a contagem de ativos, N2 e acessos concedidos. O grupo de BPs recusa sempre (422): sem BPs, ele fica vazio e some da página |
| DELETE | `/api/organizacao/n2/{id}` | remove o N2 sem ativos; 409 com a contagem |

- `GET /api/organizacao` passa a trazer `lider` (ou nulo), e em cada torre
  `ordem` e `business_partners`, e em cada N2 `ordem`, na ordem da página.
- `POST /api/organizacao/n2` com o `torre_id` do grupo de BPs cria um BP, igual
  à rota própria. `PUT /api/organizacao/torres/{id}` recusa renomear o grupo de
  BPs (422).
- Ativo de qualquer situação conta para recusar a remoção: a chave estrangeira
  já impede apagar torre ou N2 com ativo, e a mensagem diz quantos são.

## Tech for Business

- `Arvore` ganha `lider: {nome, cargo} | null`. Cada torre ganha `id`; a torre
  dos BPs vem com `bp = true` e `titulo = "Business Partners"`.
- Torres e N2 saem na ordem do cadastro. "Sem torre" continua por último.
- **A estrutura aparece na hora:** a chave da tela `org` no cache leva um
  carimbo da estrutura (maior `atualizado_em` e contagem de torre, N2 e líder),
  lido a cada pedido numa consulta só. Mudou a estrutura, a tela se remonta nas
  duas réplicas. As contagens de ativos continuam com o atraso da T14.
- A página desenha: o líder no topo; uma coluna por área, com as equipes
  embaixo; e os BPs empilhados à direita, ligados direto ao líder. Cada equipe e
  cada BP continua sendo um quadro clicável com a contagem e a cor da lente.

## Modo de edição

- Botão "Editar estrutura", visível só com `administra_dicionarios` (`/api/eu`).
- Em cada caixa: editar nome e pessoa no lugar, mover (←/→ entre áreas, ↑/↓
  entre equipes e BPs) e remover. Botões, não arrastar: funciona por teclado e
  no celular.
- No fim de cada coluna, "Adicionar equipe"; no fim das áreas, "Adicionar área";
  no fim dos BPs, "Adicionar BP". Na caixa do líder, só editar.
- Recusa de remoção mostra a frase do back, que diz o que está ligado.
- Depois de cada gravação, o front invalida a organização e a árvore, e a
  página mostra o resultado sem recarregar.

## Testes

- **Back:** migration bate com o ORM; cada rota nova na matriz I8 e com teste
  de permissão; remover vazia, recusar com ativo, com N2 e com escopo; mover nas
  pontas e no meio; criar BP cria o grupo uma vez só; a árvore sai na ordem e com
  o líder; editar a estrutura muda a árvore no pedido seguinte, com o cache
  ligado.
- **Front:** unidade do organograma (líder, colunas, BPs à direita, ordem) e do
  modo de edição; e2e criando líder, área, equipe e BP, movendo e removendo, e
  conferindo a página a cada passo.

## Fora do escopo

- Mais de dois níveis abaixo do líder.
- Arrastar e soltar.
- Mudar a regra de escopo de acesso.
