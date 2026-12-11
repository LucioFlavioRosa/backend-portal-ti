# 08 · Dúvidas e pontos de atenção

Regra desta rodada: **diante de desconforto, assuma o que já está implementado hoje e traga a dúvida ao dono
do produto no relatório final.** Esta é a lista que já se conhece. Cada etapa:

1. copia as linhas que tocam o seu código para `docs/handoff/PENDENCIAS.md` (back, série `RU-P`) ou
   `frontend/docs/PENDENCIAS.md` (front, série `F`, números novos a partir do próximo livre), no formato da
   tabela do arquivo (`# | Pendência | Provisório | Quem decide`), com o comportamento provisório atrás de um
   ponto único e **um teste que leva o número da decisão**;
2. acrescenta as dúvidas **novas** que aparecerem;
3. entrega, no relatório final, a lista completa (esta mais as novas), uma linha cada: o que o HTML pede, o que
   foi feito, o que muda se a decisão for outra.

A coluna "Se a decisão for outra" é a estimativa do tamanho da mudança.

| # | O que o HTML pede | O que existe hoje | O que o pacote assume | Se a decisão for outra |
|---|---|---|---|---|
| D-01 | Não pergunta o **modelo de gestão** | O back exige `modelo_gestao` (422 "Escolha o modelo de gestão."), menos no componente | Pergunta no passo 5, primeiro item; componente fixo em `ti` | Derivar de "Suporte" (o2) exigiria regra nova na especificação |
| D-02 | **Família do produto** (texto livre, obrigatória) | Não existe o conceito | Não renderiza | Coluna nova (migration) e rota |
| D-03 | **Tipo de aplicação** (7 opções) declarado pela pessoa | A natureza é calculada pelo servidor; sem campo para trocá-la; há 8 naturezas (inclui `extensao`) | Campo só de tela, comparado com a natureza calculada na Revisão; opções = naturezas do dicionário | Persistir o declarado (para medir divergência) pede coluna e regra; hoje divergência vira fila |
| D-04 | **Status** (4 opções, "Em implantação", "Em transição", "Desativado") | Só `em-uso`; outro valor é 422 (P76) | Linha fixa "em uso" | Reabrir P76 |
| D-05 | **Fornecedor** em texto livre, **sempre obrigatório** | `respostas_do_registro.fornecedor`, só quando a régua pede (mercado, fábrica, complemento de terceiro) e opcional em TO e dados | Segue a régua | Pedir sempre mudaria a regra de §2 |
| D-06 | **Torre** obrigatória; **líder** em seletor (3 opções em Projetos e Transformação) | Torre opcional (P14); `torre.lider` é um texto só | Torre opcional; líder somente leitura | Tornar a torre obrigatória reabre a P14; vários líderes pedem modelo novo |
| D-07 | **Owner da aplicação** (texto livre) e **BP de negócio** (texto livre) | `n2.owner` é o "owner" do N2; o BP é um N2 do grupo "Business Partners"; um ativo tem um N2 só. P46(b) deixa em aberto qual nome vale (responsável de negócio, owner ou BP) | Owner somente leitura (do N2); BP não renderiza | Resolver P46(b) antes de guardar BP ou owner por ativo |
| D-08 | **Responsável técnico** escolhido na tela | Quem registra vira o técnico; trocar tira o direito de editar de quem registrou | Campo fixo; trocar na ficha | Aceitar técnico escolhido exigiria dar direito de edição ao registrante por outro caminho |
| D-09 | **Responsável de negócio** em texto, com "Não se aplica" | Pessoa por id ou `informado{nome, email}`; perfil sem direito só escolhe cadastrada (403); sem "não se aplica" | `CampoDePessoa`; "Não se aplica" deixa vazio | "Não se aplica" com marca pede campo e regra de completude |
| D-10 | Três perguntas de triagem, **Sim/Não** | Quatro respostas (`triagem` tem 4), com "Não sei"; produto digital quando a natureza é `desenvolvida` | Pergunta as quatro e o produto digital, com "Não sei" | Derivar a 4ª das linhas de Integrações pede regra nova ("nenhuma resposta é inventada") |
| D-11 | **Tolerância** com 7 opções ("Até 15 minutos" … "Mais de 1 semana") | Dicionário: Imediato, Até 1 h, Até 4 h úteis, 1 dia útil, 2 dias úteis, 1 semana, 1 mês | Valem as do back | Trocar o dicionário é migration de dados |
| D-12 | **115 funções** em 9 blocos, com o bloco "Funções técnicas" | 101 funções em 8 blocos; 4 nomes diferentes (Toten, "Retenção de fidelização", simulação hidráulica, "Planejamento da Operação") | Catálogo do back, pelo componente de hoje | Ampliar o catálogo é migration de dados (como P74) |
| D-13 | **Suporte** com 5 opções, "empresa terceira" e **SSO** Sim/Não com "como entram" em texto | `o2` tem 7 opções; `s4` tem 4 opções fechadas; "empresa terceira" e o texto não têm destino | Perguntas `o2` e `s4` do catálogo; sem os dois textos | Guardar a empresa de suporte e o texto de login pede perguntas novas no catálogo |
| D-14 | **Como pedir acesso**: ServiceNow ou Outros, com canal em texto | `acesso_suporte_url`: só link http(s), sem credencial; opcional | Um campo de link opcional; sem o seletor | Aceitar canal em texto muda a validação (hoje 422 para o que não é link) |
| D-15 | **Tecnologias de base** em texto livre | Fora do MVP (P88); no back é uma lista ligada ao catálogo de tecnologias (`PUT /api/ativos/{id}/tecnologias`) | Não renderiza | Voltar com a flag do MVP |
| D-16 | **Onde roda** em escolha única | Escolha múltipla mais "Não sei"; não pergunta quando `dentro = sim` ou há plataforma | Segue o de hoje | Escolha única perde ativo em mais de um lugar |
| D-17 | **Integrações**: sistema em texto; "dados enviados/recebidos" em texto; como integra com 7 opções; frequência com rótulos próprios | Ligação para ativo do inventário ou sistema externo; `meio` (6 opções), `frequencia` (6), `mantido_por`; não há coluna para "dados enviados" | Linha vira até duas ligações; "dados" e "observação" juntos em `observacao`; opções do back | Coluna para o texto de dados pede migration; "Agente instalado" e "Conector nativo" não existem em `MEIOS` |
| D-18 | Tela final **"enviado para validação"** (status "A validar", e-mail ao owner e ao líder) | Não existe o estado nem o e-mail (P10); o selo "Nunca aprovado" é o análogo | Pós-envio igual ao de hoje | Fluxo de validação é um módulo novo |
| D-19 | Não pergunta **sistema principal**, **fabricante da parte**, **plataforma** nem **sistemas que dependem do componente** | O back exige esses dados conforme a natureza | Pergunta, abaixo da pergunta que dispara cada um | — |
| D-20 | Um envio só | Cada gravação de hoje escreve o seu evento de histórico ("Torre alterada", "N2 da torre alterado"…) | O registro completo reaproveita o miolo, então o histórico do ativo novo traz o `registrado` e os eventos de cada bloco | Um evento só pede ajuste no miolo (parâmetro "sem evento") e decisão sobre o histórico |
| D-21 | Não pergunta **área usuária** | Camada 1 tem o campo; P46(e) a deduz das funções | Não pergunta | — |
| D-22 | Rótulo **"Rascunho"** | O rascunho vive em memória; fechar o modal o perde | Em memória; sem persistência | Persistir (navegador ou servidor) é módulo novo |
| D-23 | `*` em muitos campos que o back aceita vazios (N2, criticidade, tolerância, responsável de negócio, suporte, documentação, SSO) | O back aceita vazio e a ficha cobra depois (completude) | Obriga na tela como o HTML (R-OBR), salvo as exceções de `02-mapa-de-campos.md` | Se for demais para quem registra, passa a "recomendado" sem bloquear o **Enviar** |
| D-24 | A Revisão não mostra profundidade | O modal de hoje mostra a profundidade prevista na "Prévia da ficha" | Uma linha de profundidade prevista na Revisão | Tirar a linha |
| D-25 | "Descartar cadastro" sem confirmação | — | Pede uma confirmação curta | Tirar a confirmação |
| D-26 | Texto "Cadastro", "aplicação", "capabilities" | `CONTEXT.md`: Registro, ativo, função de negócio | Vocabulário do `CONTEXT.md` | — |

Se, durante o trabalho, aparecer qualquer outro ponto em que o HTML e o código discordem, ou em que o
código de hoje se mostre diferente do que este pacote descreve, **o código de hoje vale** e o ponto entra aqui
(`D-27`, `D-28`…), nas pendências e no relatório.
