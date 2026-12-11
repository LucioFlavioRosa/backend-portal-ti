# 04 · Regras da tela (front)

Referência visual e de ordem: `../html/prototipo-decodificado.html` (o JavaScript do componente começa em
`class Component extends DCLogic`; a marcação usa elementos próprios `<x-dc>`/`<sc-for>`/`<sc-if>`, que **não**
existem no projeto). **Reimplemente com os componentes do projeto** (`@/shared/ui`: `Modal`, `Button`,
`Input`, `Textarea`, `Select`, `Radio`, `Checkbox`, `Segmented`, `Ajuda`, `Obrigatorio`, `LegendaObrigatorio`,
`MultiBusca`…) e os tokens do Tailwind do projeto. **Não copie** o CSS do HTML (cores e tamanhos soltos como
`#9AA3B5`). Onde o HTML e um componente do projeto pedirem coisas diferentes para o mesmo campo, vale o
componente do projeto (ele carrega as regras), e a diferença vai para `08-duvidas.md`.

## Onde mora

- Novo componente em `frontend/src/features/registro/` (nome em português sem acento, do `CONTEXT.md`; por
  exemplo `RegistroUnico.tsx`, passos em `components/passos/`, regras puras em `lib/registroUnico.ts`).
  Respeite o limite do que já existe: `RegistroAtivo.tsx` tem quase mil linhas; o modal novo **não** deve
  repetir isso (um arquivo por passo, regras fora do JSX).
- `RegistroHost` (o que escuta `EVENTO_ABRIR_REGISTRO` e é aberto pelo botão "Registro de ativo" do
  cabeçalho) passa a abrir o modal novo no modo `novo`.
- `AcoesFicha.tsx` continua abrindo `RegistroAtivo` nos modos **`confirmar`** e **`reclass`**, sem mudança de
  comportamento. O que só o modo `novo` usava e ficou sem uso sai (a regra de "sem uso" do `quality-gates`
  cobra), **sem tocar no que `confirmar` e `reclass` usam**. Na dúvida, mantenha e registre pendência.
- Reaproveite o que existe antes de criar (`codegraph_search`, `check_duplication`): `telasDaNatureza`,
  `aplicarResposta`, `pedeFornecedor`, `fornecedorOpcional`, `pedeFerramenta`, `decideSemUso`,
  `perguntaOndeRoda`, `ondeRodaEscolhido`, `REGUA`, `TRIAGEM`, `PRODUTO`, `useIdentificacao`, `useFunil`,
  `useProfundidadePrevista`, `CampoDePessoa`, `CampoFuncoesDeNegocio`, `EscolherAtivo`/`AdicionarAtivo`,
  `useOrganizacaoCadastrada`, `useRotulos`, `lib/dependencias.ts` (`MEIOS`, `FREQUENCIAS`, `MANTIDO_POR`).
  Estenda ou parametrize; não copie.

## O modal

1. Oito passos na ordem do HTML: Identificação, Responsáveis, Criticidade, Funções, Suporte, Tecnologia,
   Integrações, Revisão. Os campos de cada passo estão em `02-mapa-de-campos.md`.
2. Cabeçalho com o título do passo e a descrição (`STEPS[i].desc`), lista de passos com a contagem
   "respondidas/obrigatórias" de cada um, e "N de M obrigatórias respondidas" no total.
3. Rodapé: **← Voltar**, **Continuar →** e, no último passo, **Enviar** (desabilitado enquanto faltar
   obrigatória). A navegação entre passos é **livre** (a lista de passos e os botões "Editar/Completar" da
   Revisão levam a qualquer passo); só o envio é bloqueado.
4. "Descartar" zera o rascunho (o HTML não pede confirmação; como apagar tudo é destrutivo, peça uma
   confirmação curta com o componente de diálogo do projeto, e registre a diferença em `08-duvidas.md`). Fechar
   o modal com dados digitados segue o que o modal de hoje faz (reproduza; se o de hoje não pergunta, não
   pergunte). O rascunho vive **em memória**, como
   hoje; o rótulo "Rascunho" do HTML não promete persistência (D-22).
5. Acessibilidade como a de hoje: ao mudar de passo, o foco vai ao título do passo (`tabIndex={-1}` + `ref`);
   título de leitor de tela "Etapa N de M: …"; `aria-current="step"` no passo atual; rótulo e `required` em
   todo campo; mensagem de erro ligada ao campo. `e2e/acessibilidade.spec.ts` passa a cobrir o modal novo.

## Obrigatórias, dispensas e visibilidade (o coração da tela)

- **Calcule, não escreva à mão.** A lista de campos visíveis e obrigatórios é função pura do rascunho
  (`lib/registroUnico.ts`), com teste de unidade que cobre as naturezas (campo `sinais`, `dentro = sim`,
  componente, automação com plataforma, dados, desenvolvida com produto digital, fornecedor e fábrica).
- A régua de natureza **atravessa passos**: `campo` (passo 7) decide se `dentro`, `uso` e `quem` valem; `dentro`
  (passo 6) decide se `uso` e `quem` (passo 1) valem. Portanto `uso` e `quem` são obrigatórios **até** outra
  resposta os dispensar; quando dispensados, o campo continua visível no passo 1, desabilitado, com a frase
  "Não se aplica pelas suas respostas em <passo>", **sai da contagem** e a resposta antiga é descartada com
  `aplicarResposta`. Se a dispensa some, o campo volta a ser obrigatório.
- `dentro = sim` mostra, abaixo da pergunta, "Qual é o sistema principal?" (`EscolherAtivo`, vai em `pai`) e
  "Quem fabricou esta parte?" (`REGUA.quemDentro`). Ambos obrigatórios.
- Natureza com plataforma (`pedeFerramenta`) mostra "Em que plataforma roda?" (`ferramenta_id`). Componente
  técnico: sem funções obrigatórias, gestão `ti` fixa (sem pergunta), pergunta "Quais sistemas dependem dele?"
  (`sistemas_que_usam`), sem `s4` nem `i8`.
- Perguntas do catálogo (`o2`, `o3`, `i10`, `i8`, `s4`) vêm de `GET /api/perguntas` (texto, opções, dispensas
  por natureza e por `quem`). **Nenhum texto ou opção dessas perguntas é digitado no front.**
- Obrigatórias: R-OBR de `02-mapa-de-campos.md`. Resumo do que **não** bloqueia o envio: torre e N2 sem torre,
  fornecedor opcional de TO e dados, CMDB, link de acesso, contingência, vencimento, integrações vazias com a
  caixa "não troca dados" marcada.
- Uma resposta "Não sei" onde o catálogo a permite conta como respondida.

## Pré-checagens (rotas que já existem)

- `identificacao` quando nome e descrição mudam (como hoje; só no passo 1 e com debounce).
- `funil` a cada mudança das respostas da régua, mesmo vindo de passos diferentes; dele saem a natureza, o
  `falta`, o `confirmar` ("não sei → fila") e `pede_produto_digital`. `descartadas_pela_ultima` e
  `desconhecidas` seguem o tratamento de hoje.
- `profundidade` para a linha da Revisão (precisa da triagem completa).
- Falha de rede em pré-checagem **não bloqueia** o preenchimento; ela só impede o cálculo daquele painel, e a
  Revisão mostra "não foi possível calcular agora". O servidor revalida tudo no envio.

## Revisão e envio

- A Revisão é a conferência, nos termos do HTML (banner, painel declarado × calculado, triagem com "Ver em",
  cartões por passo). Veja o detalhe em `02-mapa-de-campos.md`, passo 8.
- **Enviar** faz **uma** chamada `POST /api/ativos` com o corpo de `03-contrato-da-api.md`, montado por uma
  função pura e testável (`corpoDoRegistro` estendida ou nova, sem duplicar a atual). O botão fica desabilitado e
  com rótulo de carregamento enquanto a chamada está em curso (sem duplo envio).
- Sucesso: `toast('Ativo registrado.')`, fecha o modal, invalida as consultas que o envio de hoje invalida
  (`useRegistrarAtivo` mostra quais), `navigate('/ativos/${id}')`. O texto "Cadastro enviado para validação…" do
  HTML **não** é usado (D-18).
- Erros: mostre **a mensagem do servidor**, sem reescrevê-la. 422 e 409 com campo identificável levam o foco ao
  passo e ao campo, com o cartão da Revisão marcado "Corrigir"; sem campo, vão num aviso no topo da Revisão.
  403 mostra a frase do servidor. 401 usa o tratamento de sessão que o app já tem. O **rascunho nunca se
  perde** com um erro.
- Nunca mande resposta que a pessoa não deu. "Pergunta pulada" e "não sei" não viram valor inventado: siga
  `hospedagensDoRegistro` e o padrão de hoje para cada um.

## Textos

- Vocabulário do `CONTEXT.md` em todo texto novo (tabela no fim de `02-mapa-de-campos.md`).
- Reaproveite as mensagens de ajuda e os exemplos de `perguntas.ts` (`REGUA`, `TRIAGEM`, `PRODUTO`,
  `EXEMPLO_DA_GESTAO`). Os do HTML são idênticos aos da régua; troque só onde o HTML trouxer texto novo
  (por exemplo, a dica "Usada para conferir o Tipo de aplicação" nas perguntas da régua: use "natureza").

## Testes

- Unidade (Vitest) das regras puras: obrigatórias por natureza, dispensas, descarte de resposta dispensada,
  corpo do envio (um teste por bloco do contrato), cálculo de Converge/Diverge/fila, contagem por passo.
- Componente (Testing Library) por passo e para a Revisão, com `fetch` falso como em
  `features/registro/__tests__/registro.test.tsx` (use `mapaDeTeste` e os dicionários de teste que já existem).
- `registro.test.tsx` mantém os testes de `confirmar` e `reclass`; os do modo `novo` migram para o modal novo
  **sem perder cenário** (liste, no plano, qual teste antigo virou qual teste novo).
- e2e (Playwright) em `e2e/registro-ficha.spec.ts`: o registro de ponta a ponta e a ficha com tudo preenchido.
- Critério de aceite: cada CA de `05-criterios-de-aceite.md` (CA-231 a CA-246) tem pelo menos um teste que o
  cita no nome.
