# 02 · Mapa de campos — HTML × vocabulário × API

Como ler: cada linha é um campo do protótipo (`../html/prototipo-decodificado.html`; os textos dos passos
estão no array `STEPS`, as opções em `OPTS`, `QD`, `TRI`, `FN`). A coluna **Destino** diz onde o valor vai. As
siglas **D-nn** remetem a `08-duvidas.md`. Os nomes de campo e de pergunta foram conferidos no código de
`9b16b24` (back) e `2f675a4` (front); se algum não bater, vale o código: ajuste o pacote na base e registre.

**Obrigatoriedade na tela** (regra R-OBR): vale o `*` do HTML, **salvo** (a) o que o back ou a especificação
já decidiram em contrário (torre opcional, P14; situação fixa, P76; funções fora do componente, modelo de
gestão), e (b) o que a regra da natureza ou a dispensa do catálogo tira da pessoa (`telasDaNatureza`,
`dispensas`, `nao_se_aplica_a_*`). Pergunta dispensada não conta, não aparece como obrigatória e **não vai ao
servidor**. O total "N de M obrigatórias" é calculado a cada resposta.

Legenda de **Situação**: **Mapeado** (destino claro) · **Adaptado** (destino claro, com ajuste) · **Só tela**
(não vai ao servidor) · **Sem destino** (não renderizar; D-nn) · **Novo** (o HTML não pergunta e o back exige ou
já pergunta hoje).

## Passo 1 · Identificação

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| Nome | sim | `nome` | Pré-checagem `POST /api/registro/identificacao` como hoje: aviso "Pode já estar no inventário" (`duplicado_parecido`), aviso de tecnologia (`parece_tecnologia`) com a caixa "É uma instância própria, não a tecnologia" → `instancia_propria`. Máximo 200 caracteres | Mapeado |
| Família do produto | sim | — | O back não tem o conceito | Sem destino (D-02) |
| Tipo de aplicação | sim | só tela | Comparado, na Revisão, com a `natureza` que o servidor calcula (`POST /api/registro/funil`). Opções: as `naturezas` do dicionário (`GET /api/dicionarios`), com o rótulo do dicionário, **não** as sete do HTML. Correspondência de apoio: Sistema de mercado = `produto_mercado`, Módulo de plataforma = `modulo`, Solução desenvolvida = `desenvolvida`, Componente técnico = `componente`, Automação operacional (TO) = `automacao_to`, Automação de processo = `automacao`, Dados e analytics = `dados`; `extensao` não existe no HTML. **Nunca é enviado**: a natureza é do servidor | Só tela (D-03) |
| Status | sim | `situacao` = `em-uso` | Não se pergunta (P76, `SITUACAO_DO_REGISTRO`): mostre uma linha fixa "Situação: em uso — só se registram ativos em produção". "Em implantação", "Em transição/descontinuação" e "Desativado" **não** são oferecidos | Adaptado (D-04) |
| Descrição | sim | `descricao` | Máximo 4000 caracteres (`exigir_tamanho_da_identificacao`) | Mapeado |
| Fornecedor (texto livre) | sim, sempre | `respostas_do_registro.fornecedor` | Só aparece quando `pedeFornecedor(respostas)`; **opcional** quando `fornecedorOpcional` (TO e dados); some nos demais casos. Fica logo abaixo de "Quem construiu" | Adaptado (D-05) |
| qPapel — "Qual é o papel principal dele?" | sim | `respostas_do_registro.uso` | Opções e textos de `REGUA.uso`. Dispensada quando `decideSemUso(respostas)` (campo `sinais`/`supervisorio` ou `dentro = sim`) | Mapeado |
| qBuild — "Quem construiu este ativo?" | sim | `respostas_do_registro.quem` | Opções de `REGUA.quem` (inclui "Não sei"). Dispensada quando `telasDaNatureza` não traz `quem` (campo `sinais`/`supervisorio`, `dentro = sim`, ou `uso` ∈ b, g, c, d) | Mapeado |

## Passo 2 · Responsáveis

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| Torre | sim | `torre_id` | **Opcional** (P14: "a torre é opcional no registro, dentro do escopo de quem registra"; no código, `registrar` só confere que a torre escolhida existe: "Escolha uma torre cadastrada."). Opções: `GET /api/organizacao`, as que o modal atual oferece. Dados da torre vêm do back, **não** do objeto `TORRES` do HTML | Adaptado (D-06) |
| Líder da torre | sim | — | Somente leitura: `torre.lider` (um texto). O seletor com três opções do HTML (Projetos e Transformação) não existe | Só tela (D-06) |
| N2 | sim | `n2_id` | Lista = `torre.n2[]` da torre escolhida; só habilitado com torre; obrigatório quando a torre tem N2. O servidor confere que o N2 é da torre | Mapeado |
| Owner da aplicação (texto livre) | sim | — | Somente leitura: `n2.owner` do N2 escolhido ("N2 da torre e owner" é um campo da Camada 1). "—" quando vazio | Só tela (D-07) |
| Responsável técnico | sim | automático | É **quem registra** (vira responsável técnico no servidor, como hoje). Mostre "Responsável técnico: você (nome)", sem campo editável; trocar é na ficha | Adaptado (D-08) |
| BP de negócio + "Não se aplica" | sim | — | No back o BP é um N2 do grupo "Business Partners"; um ativo tem um N2 só | Sem destino (D-07) |
| Responsável de negócio + "Não se aplica" | sim | `responsavel_negocio_id` ou `responsavel_negocio_informado{nome, email?}` | `CampoDePessoa` como na ficha (`FormDaCamada1`). Perfil não superusuário só escolhe pessoa já cadastrada; nome novo é 403 "escolha uma pessoa da lista". "Não se aplica" → vazio, sem marca (o back não tem "não se aplica" aqui) | Adaptado (D-09) |

## Passo 3 · Criticidade (triagem)

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| tri1 "Ele sustenta um processo crítico do negócio?" | sim | `triagem[0]` | `sim` / `nao` / `nao_sei` (a tela de hoje oferece "Não sei"; ele conta como "não": P1) | Mapeado |
| tri2 "Ele guarda ou usa dados pessoais ou sensíveis?" | sim | `triagem[1]` | idem | Mapeado |
| tri3 "Ele fica acessível pela internet ou é operado por uma empresa terceira?" | sim | `triagem[2]` | idem. Com SaaS em "Onde roda", o servidor grava a origem `derivada` (`origens_da_triagem`); reproduza o que o modal de hoje mostra nesse caso | Mapeado |
| (não existe) "Ele troca informações com 5 ou mais sistemas?" | — | `triagem[3]` | O back recebe **quatro** respostas. Pergunte aqui, com a dica de hoje (`TRIAGEM[3]`). Não derive das linhas da tabela de Integrações | Novo (D-10) |
| (não existe) "É gerido como produto digital…?" | — | `produto.produto` | Só quando o funil devolver `pede_produto_digital` (natureza `desenvolvida`). Texto de `PRODUTO` | Novo (D-10) |
| Criticidade (chips) | sim | `criticidade` | Valores do dicionário `criticidades` (Crítica, Alta, Média, Baixa: iguais aos do HTML). Informada pela pessoa vale mais que a derivada (`criticidade_derivada`) | Mapeado |
| Tolerância à parada | sim | `tolerancia` | Valores do dicionário `tolerancias` (Imediato, Até 1 h, Até 4 h úteis, 1 dia útil, 2 dias úteis, 1 semana, 1 mês). **As opções do HTML ("Até 15 minutos" … "Mais de 1 semana") não valem** | Adaptado (D-11) |

## Passo 4 · Funções de negócio

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| Funções (busca + chips, 9 blocos, 115 nomes) | sim, ≥ 1 | `funcoes` (ids) | Catálogo do back (`GET /api/funcoes`, 8 blocos e 101 funções), pelo componente `CampoFuncoesDeNegocio`. Mínimo uma, **exceto no componente técnico**. Nomes do HTML que diferem do catálogo (Toten × Totem, "Retenção e fidelização", simulação hidráulica, "Planejamento da Operação (Água/Esgoto)") e o bloco "Funções técnicas" **não** entram: ampliar o catálogo é migration de dados e pede decisão | Adaptado (D-12) |

## Passo 5 · Suporte e continuidade

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| (não existe) Modelo de gestão | — | `modelo_gestao` | O back exige (`422 "Escolha o modelo de gestão."`), menos no componente (sempre `ti`). Primeira pergunta do passo, com as opções do dicionário `gestoes` e os exemplos de hoje (`EXEMPLO_DA_GESTAO`) | Novo (D-01) |
| Suporte (5 opções) | sim | `respostas_da_ficha` → `o2` | Pergunta `o2` "Quem dá suporte no dia a dia?", **sete** opções do catálogo (inclui "Área de negócio + TI" e "A própria área de negócio") | Adaptado (D-13) |
| Qual empresa terceira? | sim, se não interna | — | Sem destino. Não confundir com `fornecedor` do passo 1 | Sem destino (D-13) |
| Como pedir acesso (ServiceNow / Outros) | sim | `acesso_suporte_url` | Campo opcional "Link para pedir acesso ou suporte": só http(s), sem usuário e senha embutidos (422). O seletor ServiceNow/Outros e o texto do canal não têm destino | Adaptado (D-14) |
| Código na CMDB | opcional | `cmdb_codigo` | Dispensado quando a gestão é `isolada` | Mapeado |
| Documentação (Sim/Não) | sim | `respostas_da_ficha` → `i10` | `Sim` / `Não` do catálogo | Mapeado |
| Contingência | opcional | `respostas_da_ficha` → `i8` | Três opções do catálogo (`Sim, testada`, `Sim, nunca testada`, `Não existe`). Dispensada no componente | Mapeado |
| Vencimento do contrato/licença | opcional | `respostas_da_ficha` → `o3` | Pergunta tipo `mes`. Dispensada quando `quem` ∈ ti, area, livre e na natureza `dados` | Mapeado |

## Passo 6 · Tecnologia e acesso

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| Onde roda (uma escolha, 4 opções) | sim | `hospedagens` | Escolha **múltipla**, mais "Não sei", como hoje; dicionário `hospedagens`. Só pergunta quando `perguntaOndeRoda(r, natureza)` (não pergunta quando `dentro = sim` ou quando há plataforma escolhida: herda). A sugestão `ondeRodaEscolhido` continua. Com `dentro = sim` ou `ferramenta_id`, **não** envie (422) | Adaptado (D-16) |
| SSO Sim/Não + "como entram" | sim | `respostas_da_ficha` → `s4` | Pergunta `s4` com as quatro opções fechadas do catálogo. O texto livre "como as pessoas entram" não tem destino. Dispensada no componente. A resposta "SSO pelo Microsoft Entra ID" cria sozinha a ligação de infraestrutura (`ligacoes_por_resposta`) | Adaptado (D-13) |
| Tecnologias de base | opcional | — | Fora (MVP; `tecnologiasNaFicha()` é falso; P88) | Sem destino (D-15) |
| qDentro — "Ele roda dentro de outro sistema?" | sim | `respostas_do_registro.dentro` | `nao` / `sim` / `ns`. Com `sim`, o servidor exige `pai` (o sistema principal, `EscolherAtivo`) e `quemDentro` (`REGUA.quemDentro`): mostre as duas logo abaixo | Mapeado + Novo (D-19) |
| (não existe) Plataforma em que roda | — | `ferramenta_id` | Quando `pedeFerramenta(natureza, quem)`: automação, dados e low-code da área. Mesmo componente de hoje (`EscolherAtivo`) | Novo (D-19) |
| (não existe) Sistemas que usam o componente | — | `sistemas_que_usam` | Só no componente técnico (até 50) | Novo (D-19) |

## Passo 7 · Integrações

| Campo no HTML | Obrig. HTML | Destino | Regra no registro único | Situação |
|---|---|---|---|---|
| qEquip — "Ele se comunica com equipamentos da operação?" | sim | `respostas_do_registro.campo` | Opções de `REGUA.campo`. É a **primeira** pergunta da régua: o que ela responde dispensa `dentro`, `uso` e `quem` dos passos 1 e 6 | Mapeado |
| "Não troca dados com outros sistemas" | sim (ou linhas) | `sem_dados = true` | Grava a resposta `d1` (frase "sem dados") como hoje. Exclui as linhas | Mapeado |
| Linha: sistema (texto livre) | sim | `ligacoes[].destino_externo` ou `ligacoes[].destino_id` | Escolher um ativo do inventário (`AdicionarAtivo`) ou digitar o nome de um sistema externo, como no editor de dependências | Adaptado (D-17) |
| Linha: como integra (7 opções) | sim | `ligacoes[].meio` | As seis opções de `MEIOS` do front (`lib/dependencias.ts`) | Adaptado (D-17) |
| Linha: envia dados / frequência / observação | por linha | uma ligação `sentido = envia` | `observacao` ← texto "dados enviados" e "observação"; `frequencia` das seis opções de `FREQUENCIAS` | Adaptado (D-17) |
| Linha: recebe dados / frequência / observação | por linha | uma ligação `sentido = recebe` | idem | Adaptado (D-17) |

Uma linha do HTML vira **até duas** ligações (uma por sentido preenchido). O `tipo` é sempre `dados`; o `fluxo`
é `negocio` (o servidor aplica o padrão); a `situacao` é `ativa`. O detalhe `meio/frequencia/mantido_por`
obedece às mesmas regras de `PUT /dependencias` para cada perfil; confirme no código e, se algum perfil não
puder gravar o detalhe, a tela não mostra essas colunas para ele.

## Passo 8 · Revisão

Sem destino de dados: é cálculo no cliente sobre o rascunho, mais as pré-checagens que já existem.

| Elemento do HTML | Regra |
|---|---|
| Banner "tudo certo" / "falta responder" | Conta as obrigatórias visíveis; o botão **Enviar** só habilita com todas |
| Painel "Tipo da aplicação · declarado × triagem" | DECLARADO = o tipo escolhido no passo 1; CALCULADO = `natureza` do último `POST /api/registro/funil`; RESULTADO = **Converge** (iguais), **Diverge** (diferentes) ou **"Não sei → fila de classificação"** (a régua devolve `confirmar`). Divergir não bloqueia o envio: vale a natureza do servidor |
| Respostas da triagem com "Ver em …" | As quatro respostas, com o passo onde mudar |
| Cartões por passo | "Completo" ou "N faltando", com **Editar**/**Completar** (volta ao passo) |
| (acréscimo) Profundidade prevista | Uma linha com o resultado de `POST /api/registro/profundidade`, que o modal de hoje já mostra na "Prévia da ficha" (D-24) |
| Tela de sucesso "Cadastro enviado para validação…" | **Não existe** (D-18). Depois de enviar: toast "Ativo registrado.", fecha o modal, navega para `/ativos/{id}`, como hoje |

## Vocabulário (CONTEXT.md vale)

| No HTML | Na tela, no código e nas mensagens |
|---|---|
| cadastro, cadastrar, aplicação | registro, registrar, ativo |
| tipo de aplicação | natureza |
| capabilities / mapa de capabilities | funções de negócio / "Para que serve" |
| triagem | continua "triagem" (é o nome do campo e da seção da ficha) |
| validação / "A validar" | não existe; o selo "Nunca aprovado" é o análogo |
