<!-- anti-duplicacao: kit_engfenharia -->
## Fluxo do kit

Se o projeto tiver a skill `entrega`, o kit orquestra todo pedido que altera código: a
`entrega`, ou a `rodada` quando o pedido tem várias fases, conduz o passo a passo e chama cada
skill no passo em que ela serve (`tdd`, `code-review`). Outra skill ou plugin (como o
`brainstorming` do superpowers) só roda quando um passo do kit a chama ou quando a pessoa pede
essa skill pelo nome; a pessoa também pode pedir, com todas as letras, para não usar o kit
naquele pedido. Pergunta, explicação e leitura não abrem fluxo.

## Ao escrever código

1. Procure o que já existe com `codegraph_search`, pondo **3 palavras** do negócio na mesma
   consulta: uma palavra só se perde entre nomes parecidos. Leia o que interessa com
   `codegraph_explore`, que devolve muito texto, só depois de achar o candidato. A busca é
   por palavras (nome, docstring e comentário), sem radical nem sinônimo: tente o começo da
   palavra (`valid`, `venc`) e sinônimos, e refaça com outras palavras antes de concluir
   que não existe.
2. Achou um molde? Não copie: estenda ou parametrize a função original.
3. Depois de escrever cada função nova, chame `check_duplication` com o código dela e
   `kinds: ["exact", "renamed", "similar"]`. Se voltar ocorrência, reutilize a função
   apontada.
4. Toda função, método ou classe pública nova leva docstring. É por esse texto que a
   próxima busca vai achar o código. Modelo:

   ```
   Valida o vencimento do boleto (prazo, data limite, expiração).

   Regra que o código não mostra, em poucas linhas (opcional).

   Args:
       hoje: data de referência, horário de Brasília.
   Returns:
       True se já venceu.
   Raises:
       BoletoSemDataError: boleto sem data de vencimento.
   ```

   - Primeira linha: o que faz, com verbo no presente, até uns 100 caracteres, termos do
     negócio e de 3 a 5 sinônimos entre parênteses no fim, os que alguém usaria para buscar.
   - Parágrafo curto só para regra, unidade ou armadilha que o código não mostra.
   - `Args`: uma linha por parâmetro, dizendo o que ele significa (unidade, formato, regra,
     valor especial). `Returns`: o que o valor quer dizer. `Raises`: só o que quem chama
     precisa tratar. Linha que só repete o nome ou o tipo não entra; função trivial fica
     só com a primeira linha.
   - **Nunca registre histórico nem decisão no docstring** ("antes fazia", "foi movida",
     "escolhemos X porque", versão, data, TODO). O docstring descreve o que o código faz
     hoje. Evolução e decisão vão para `docs/historico.md` (regra 5).
   - Em linguagem sem docstring (TypeScript), um comentário `/** */` imediatamente acima
     da declaração, com a mesma estrutura: comentário dentro do corpo ou no fim da linha
     não é indexado.
5. Mudança ou decisão que vale lembrar (por que se escolheu um caminho, o que foi movido,
   o que foi descartado) vai em `docs/historico.md`, não em docstring nem em comentário.
   Crie o arquivo se não existir. Uma entrada nova no topo, objetiva, de 1 a 3 linhas:
   `AAAA-MM-DD | área | o que mudou | por quê | PR ou commit`. Se o projeto já tiver um
   `CHANGELOG`, use-o no lugar.
6. Antes de abrir o PR, se o projeto tiver `quality-gates.toml`, rode `quality-gates` e
   corrija cada falha pela linha "Como corrigir".

## Ao revisar um PR

1. Se o projeto tiver `quality-gates.toml`, rode
   `quality-gates --base origin/main`.
2. Para cada função nova do diff, procure equivalente:
   `npx @colbymchenry/codegraph@1.6.7 query <nome>`.
3. Confira os docstrings novos: primeira linha com sinônimos, `Args`/`Returns` que dizem o
   que o tipo não diz, e nenhum histórico ou decisão (isso vai em `docs/historico.md`).
   Peça para refazer o vazio, o verboso e o que conta a história do código.
4. Rode os testes que
   `npx @colbymchenry/codegraph@1.6.7 affected <arquivos alterados>` listar.
<!-- /anti-duplicacao -->

## Gates de qualidade

Não altere o quality-gates.toml, os contratos de arquitetura nem a chamada do pipeline
para fazer um gate passar.
