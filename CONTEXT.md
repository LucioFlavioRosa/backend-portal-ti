# Portal de TI / Mapa de Tecnologia — vocabulário

O inventário dos ativos de tecnologia da Aegea, com a ficha de cada um, as
dependências entre eles e as versões de software de que dependem. Back e front
usam os mesmos nomes de propósito. Onde há um nome a evitar, ele vem em
_Evite_.

## O que se inventaria

**Ativo**:
Algo que a Aegea usa, opera ou paga e que tem um responsável: um sistema, um
módulo, um robô, um painel, um serviço de infraestrutura. É a linha do
inventário e tem uma ficha. "SAP S/4HANA da Aegea" é um ativo.
_Evite_: sistema (é só um tipo de ativo), aplicação, item, CI (CI é o código na CMDB)

**Tecnologia**:
Uma versão de software publicada por um fabricante, que vários ativos podem
usar: "SQL Server 2019", "S/4HANA 2023", "Windows Server 2016". Mora no
Catálogo de tecnologias, não no inventário. Não tem responsável, e sim uma
data de fim de suporte. Para saber se é tecnologia, pergunte: "outra empresa
poderia ter exatamente isso?". Se sim, é tecnologia; se é a instalação da Aegea,
com dono e usuários, é ativo.
_Evite_: componente (nome interno antigo), produto (é só um campo), software

**Instância própria**:
Um ativo cujo nome coincide com o de uma tecnologia porque é a instalação
própria dela na Aegea: um cluster SQL Server compartilhado que tem dono. É
quem registra que marca; sem a marcação, o registro é bloqueado.

**Tecnologia de base**:
A ligação entre um ativo e as tecnologias em que ele roda (banco, sistema
operacional, runtime, release do produto). Não se aplica a ativo só em SaaS,
nem a módulo, que herda as do sistema principal.

**Identificador técnico**:
Um nome pelo qual o ativo aparece numa ferramenta: o grupo de recursos do Azure, o ID do
aplicativo no Entra ID, o catálogo do Databricks, o rótulo do Illumio. Serve para a varredura
casar o ativo sem depender do nome. Opcional, e só Arquitetura e Plataforma veem.
_Evite_: tag, ID (sozinho), chave

**Varredura**:
A leitura periódica de uma ferramenta da plataforma (Entra ID, Azure, Databricks, Illumio) que traz,
para os ativos, o que a ferramenta sabe deles. Cada rodada tem fonte e data de coleta.
_Evite_: scan, IA, detecção, automático

**Rodada da varredura**:
O que uma fonte coletou numa data (a Databricks de 04/11/2026, por exemplo). O importador grava um
evento por ativo e por rodada, e a coleta mais nova substitui a anterior da mesma fonte.
_Evite_: execução, job, scan

**Sugestão da varredura**:
O que uma varredura indica para um ativo e que ainda espera uma pessoa confirmar, corrigir ou
descartar. Aparece na ficha com a fonte e a data, mas não é resposta, não gera derivado nem
ligação e não conta nos indicadores. Se diverge do que uma pessoa disse, não grava: abre uma
divergência.
_Evite_: resposta automática, detectado, sugestão da IA

**Veio da varredura** (dependência):
A dependência confirmada a partir de uma sugestão da varredura guarda a fonte, a data da coleta e
a evidência que a sustentavam (fluxos, porta, última vez vista). Vale igual à digitada: se edita
e se apaga na ficha como as outras.
_Evite_: dependência automática, detectada

**Sugestão de identificador**:
Um identificador técnico que a varredura propõe para o ativo de nome mais parecido com o nome de
sistema de uma linha que não casou por identificador ("achou o aplicativo X, parecido com este
ativo. É ele?"). Só quem edita o ativo a vê; confirmada, vira identificador técnico e os dados
daquele nome entram na próxima aplicação; descartada, não volta.
_Evite_: casamento automático, ativo provável, match

**Casamento**:
Achar o ativo cadastrado de uma linha da varredura: pelo identificador técnico igual (na hora),
ou pelo nome parecido (só sugestão de identificador). Identificador de vários ativos, empate no
nome e linha sem par viram só contagem. Nenhum ativo é criado.
_Evite_: match, vínculo, conciliação (é o trabalho fora do portal)

**Detalhes da varredura**:
A fotografia, com data, dos objetos que a varredura encontrou numa ligação do ativo: catálogos,
schemas, tabelas, views, jobs, pipelines, conexões e volumes. Só leitura e só a coleta mais
recente; não é resposta nem sugestão, e a fonte da verdade continua sendo a ferramenta.
_Evite_: inventário do Databricks, metadados (sozinho)

**Sentido** (do objeto da varredura):
Se o ativo lê, escreve ou lê e escreve aquele objeto, pelo que a linhagem e a ação de acesso do
Databricks mostram. Ação fora da lista conta o acesso e não dá sentido.
_Evite_: direção, fluxo (é o da ligação de dados)

**Plataforma da varredura**:
O ativo que é a própria ferramenta da coleta (hoje, só o Databricks), marcado na ficha pelo
identificador técnico "Varredura · Plataforma da coleta". É a outra ponta dos detalhes da
varredura: cada ativo com detalhes ganha uma sugestão de ligação de dados com ela, no sentido dos
detalhes (leitura: plataforma → ativo; escrita: ativo → plataforma). Só vale com um único ativo
marcado; o nome do ativo não conta.
_Evite_: ativo Databricks (pelo nome), plataforma (sozinho, é a área de TI)

**Importação da varredura**:
Um CSV da conciliação subido pela tela: primeiro simulado, depois aplicado, com o histórico e os
relatórios guardados. Usa os mesmos importadores dos comandos.
_Evite_: upload (sozinho), carga

**Importação bruta**:
Os arquivos de uma coleta (Databricks, Azure, Entra, Illumio) subidos pela tela como vieram, em
partes, numa importação só. O portal lê parte a parte e guarda só o **resultado já casado** (o que
cada ativo cadastrado recebe) até aplicar ou por 24 horas.
_Evite_: upload grande, carga bruta

**Envio único**:
A coleta sobe uma vez só: o que espera uma sugestão de identificador fica guardado e entra no
ativo quando alguém confirma a sugestão, sem subir os arquivos de novo.
_Evite_: reenvio, segunda importação

**Ponta pendente**:
A ponta de um achado da importação bruta que não casou por identificador, mas pode virar
sugestão de identificador (casou por nome parecido, ou tem um identificador que o grafo da
coleta liga). Fica como a lista dos identificadores dela, nunca como ativo.
_Evite_: ponta sem par (essa é só contagem), ponta provável

**Guarda**:
Onde ficam, por importação, os achados com ponta pendente (`dado_da_sugestao`): na simulação,
tudo o que pode virar sugestão; ao aplicar, só o que tem sugestão pendente, por 30 dias.
_Evite_: área do resultado (é a do que já casou), fila, cache

**Índice da guarda**:
Na simulação, o recurso da Azure ou o aplicativo do Entra ID que só casa por sugestão, pelo nome
e com os identificadores que esperam a sugestão: a ligação, o uso e o login que o citam pelo nome
ficam pendentes em vez de sem par. Nunca entra no ativo e sai ao aplicar.
_Evite_: recurso pendente (o recurso não fica guardado), índice da coleta (é o do que já casou)

**Dados guardados**:
As linhas da guarda que esperam uma sugestão de identificador: entram ao confirmar, saem ao
descartar ou depois de 30 dias. A ficha mostra quantas em cada sugestão.
_Evite_: dados pendentes, dados sugeridos

**Linha-base**:
O que cada ativo já recebeu da importação nos grupos que a coleta nova troca inteiros (detalhes
do Databricks, login, uso), guardado junto dos dados guardados. Ao confirmar, a linha-base e o
que entrou refazem a coleta do ativo inteira, para a confirmação não apagar o que ele tinha.
Não é a fotografia dos **Detalhes da varredura**, que é o que o ativo mostra; é a cópia de
trabalho para refazê-la.
_Evite_: base (sozinho), fotografia

**Linha ignorada**:
Linha certa da importação bruta que não diz nada sobre um sistema (arquivo no storage, destino só
com IP, recurso auxiliar) e que o portal descarta de propósito, contando o motivo. Não é linha
**rejeitada**, que está errada ou não pode ser lida.
_Evite_: descartada, pulada

**Uso medido**:
Quanto o ativo é usado de fato: se está sem uso há mais de 90 dias, quantas pessoas usam e quantos
acessos teve no mês, sempre com a data da medição e de onde veio (uma pessoa ou uma varredura).
Informação de apoio: a medição mais recente vale e não entra na completude.
_Evite_: licenças (é a `o5`), usuários ativos (sem a data)

**Login do ativo**:
Quantos logins com sucesso e com falha o Entra ID viu no aplicativo do ativo no período da coleta, e quando foi o último. Só contagem e data: nenhuma pessoa. "Pessoas distintas" fica sem informação.
_Evite_: acessos, usuários do sistema

**Uso por fonte**:
O que cada fonte da varredura mediu no ativo: se houve atividade nos 90 dias antes da coleta, a
contagem dela e a data. Combinadas, dizem se o ativo foi **usado nos últimos 90 dias**: sim se
alguma mostra atividade, não só quando todas as que cobrem o ativo não mostram nada, e sem
informação nos demais casos.
_Evite_: uso real, telemetria

## A classificação

**Natureza**:
O que o ativo é, em oito classificações fechadas: Produto de mercado, Módulo de
plataforma, Extensão de plataforma, Solução desenvolvida, Automação de
processo, Automação operacional (TO), Dados e analytics, Componente técnico.
Ela decide quais perguntas a ficha faz. No registro, sai das respostas. Quando a das
respostas difere da informada (o Tipo declarado, no registro novo; a da ficha, na edição),
quem grava escolhe qual vale: a **Natureza que vale**. Na **Reclassificação** e ao concluir a
classificação da fila, quem edita o ativo a escolhe direto numa lista. Na edição do registro, o
Tipo declarado diferente da natureza atual é a informada; sem régua que dê uma natureza, ele vale
direto.
_Evite_: tipo, categoria, classe

**Natureza que vale**:
A escolha, ao gravar o registro, entre a natureza das respostas (`respostas`) e a informada
(`informado`), quando as duas existem e diferem. Na tela, a pergunta é `Pelas respostas o tipo
é X; você deu Y. Qual vale?`. A escolha fica no histórico (`natureza_escolhida`).
_Evite_: divergência (é outro conceito, da qualidade)

**Plataforma-pai**:
O ativo dentro do qual um módulo ou uma extensão roda. O módulo é do mesmo
fabricante da plataforma-pai. A extensão pode ser **de terceiro** (outro
fornecedor) ou **da Aegea** (customização).

**Parte de**:
Uma customização da Aegea dentro de uma solução que também é da Aegea. Não
vira extensão: entra como parte da Solução desenvolvida.

**Modelo de gestão**:
Quem cuida do ativo, em quatro opções: Gerida pela TI; Gerida por negócio e
tecnologia; Gerida pelo negócio com fornecedor; Ferramenta isolada do negócio.
Muda o texto das perguntas e quem responde cada camada.
_Evite_: governança, dono

**Registro**:
O modal que cria o ativo e, depois, edita a ficha dele, em oito passos: Identificação →
Responsáveis → Criticidade → Funções de negócio → Suporte e continuidade → Tecnologia e
acesso → Integrações → Revisão e envio. É onde a natureza sai das respostas da régua. Na
edição, o nome fica só para leitura; a classificação (régua, gestão, triagem e produto digital)
é editável e muda como na Reclassificação (ou conclui a da fila).
_Evite_: cadastro (cadastro é do catálogo), onboarding

**Funil**:
O contador que o registro mostra a cada resposta: "Classificações possíveis: 2
de 8". Ele só estreita e nunca descarta a classificação que vai ser a final.

**Não sei**:
Resposta de uma pessoa, válida em qualquer pergunta e nos campos da lista fechada do
registro (`ativo.campos_nao_sei`). Na régua e no modelo de gestão, manda o ativo para a fila
de classificação; na triagem, conta como "não" (ver `PENDENCIAS.md`); na ficha, fica
registrado como resposta, com quem e quando na trilha, e conta como pendência ("Não sei:
{campo}"). Substitui o valor que havia: o campo nunca guarda os dois. Nome, descrição,
status, produto digital e Owner não aceitam "Não sei".
_Evite_: a confirmar, sem resposta (são outros conceitos)

**Sem resposta**:
Ninguém respondeu ainda: o código `confirmar` de onde roda e do status. Não é resposta, ao
contrário do "Não sei"; na ficha, o campo aparece como **Faltando**.
_Evite_: a confirmar, Não sei

**Faltando**:
O rótulo da pendência de um campo que ninguém respondeu.
_Evite_: a confirmar

**Fila de classificação**:
Os ativos ativos sem natureza ou sem modelo de gestão. Quem edita o ativo
confirma e conclui a classificação. Ativo na fila não pode receber selo. Na tela, a
natureza dele aparece como **Na fila de classificação**.
_Evite_: backlog, pendentes, natureza a confirmar

**Reclassificação**:
A mudança de natureza, gestão ou profundidade de um ativo já classificado, feita
por quem edita o ativo. Vale na hora, sem pedido nem aprovação, e fica no
histórico com quem, quando, antes e depois. A justificativa é opcional.
Basta escolher a natureza (e o sistema principal do módulo e da extensão): a
régua e a triagem ficam como estavam.
Os pedidos que esperavam aprovação quando a regra mudou ficaram arquivados sem
aplicar.
_Evite_: pedido de reclassificação, aprovação da Arquitetura

## A profundidade e a ficha

**Triagem**:
As quatro perguntas de sim ou não do passo Profundidade: processo crítico;
dados pessoais ou sensíveis; acessível pela internet ou operado por terceiro;
troca com 5 ou mais sistemas.

**Profundidade** (nome interno, fora da tela):
Quanto a ficha precisa ter, pelo número de "sim" na triagem: 0–1 **Básica**,
2 **Intermediária**, 3–4 **Profunda**. Mede o risco do ativo, não o tamanho. Segue no
código, no banco e na API, mas nenhuma tela diz "profundidade".
_Evite_: nível, tier (só no nome interno)

**Camada** (nome interno, fora da tela):
Um bloco da ficha. A Camada 1 é a **Paisagem**: o que é, quem responde, onde
roda e criticidade. As outras são 2 Dependências, 3 Responsáveis e contrato,
4 Impactos e continuidade e 5 Dados e segurança. A Básica pede só a Camada 1;
a Intermediária acrescenta as perguntas de nível intermediário; a Profunda,
todas. Segue no código e na API; a ficha mostra os dados nos passos do Registro.
_Evite_: aba, seção, etapa

**Pergunta aplicável**:
Uma pergunta que vale para este ativo: o nível dela cabe na profundidade, a
natureza dele está entre as naturezas da pergunta e nem a natureza nem a gestão
a dispensam. Uma pergunta dispensada aparece com o motivo ("módulo: herda da
plataforma-pai").

**Derivado**:
Uma resposta que o servidor preenche a partir de outra resposta já dada (ex.:
"Onde roda: SaaS do fornecedor" → RPO "Responsabilidade do fornecedor"). Fica
marcado com a origem, e quem responde pode corrigir.
_Evite_: automático, inferido, sugestão de IA

**Origem**:
De onde veio um valor: `declarada` (uma pessoa respondeu), `confirmada` (uma
pessoa confirmou a proposta), `padrao` (valor da carga, nunca respondido),
`alterada` (corrigida depois), `derivada` (ver Derivado), `proposta` (proposta
do portal à espera de confirmação).

**Completude**:
O percentual da ficha preenchido: campos da Camada 1 (proposta conta meio) mais
as perguntas obrigatórias respondidas, sobre o total aplicável.

**Pendência**:
Uma pergunta obrigatória sem resposta ou com "Não sei", ou um campo aplicável em falta ou com
"Não sei". O selo bloqueado diz "Bloqueado: N pendências".

**Documentação**:
A resposta da i10 ("Existe documentação (manual do usuário e documentação
técnica)?"). Com "Sim", aponta a versão atual da documentação.

**Versão da documentação**:
Cada link ou arquivo enviado como documentação do ativo, numerado 1, 2, 3... A
de número mais alto é a atual; as outras são as versões anteriores. Uma versão
não se altera nem se apaga (tabela `documentacao_versao`). O arquivo é guardado
como evidência da i10.
_Evite_: anexo da documentação, revisão

## A qualidade

**Divergência**:
Duas fontes que dizem coisas incompatíveis sobre o mesmo ativo: a triagem
contra o que a ficha registra, a criticidade contra a tolerância à parada, o
modelo de gestão contra quem dá suporte. É **calculada** a cada leitura. Fica
aberta até alguém corrigir um dos lados ou justificar.
_Evite_: conflito (nome interno), erro, alerta

**Selo de qualidade**:
A afirmação, assinada pelo aprovador, de que a ficha está correta naquela
data. Tem três estados: Nunca aprovado, Aprovado e Verificação necessária.
Vale 12 meses na Básica e na Intermediária e 6 meses na Profunda.
_Evite_: certificação, validação, aprovação (é o gesto, não o estado)

**Quebra do selo**:
Um fato que, depois da aprovação, tira a ficha de "Aprovado": edição da ficha,
reclassificação, divergência nova, prazo vencido, exceção vencida,
tecnologia que perdeu o suporte.

**Aprovador**:
Quem pode dar o selo a uma ficha: o Owner do ativo, dentro ou fora da TI. O superusuário
aprova como contingência (P106).

## O catálogo

**Catálogo de tecnologias**:
A lista única de versões de software com data de fim de suporte. É o **único**
caminho de cadastro de tecnologia. Toda linha tem fonte da data (página do
fabricante ou contrato) e o nome de quem cadastrou.

**Situação de suporte**:
Calculada pela data: Suportado (mais de 365 dias até o fim do suporte padrão),
Fim próximo, Só suporte estendido, Sem suporte, Data desconhecida.

**Radar**:
A decisão da Arquitetura sobre uma tecnologia: Adotar, Manter, Evitar,
Proibido. "Proibido" bloqueia o uso em ativo novo.
_Evite_: padrão (só no nome da visão antiga), status

**Exceção (risco aceito)**:
A permissão, com prazo e justificativa, para um ativo continuar numa tecnologia
sem suporte ou proibida. Enquanto vale, a tecnologia não conta como risco do
ativo; quando vence, quebra o selo.

## As leituras

**Dependência**:
Uma ligação entre dois ativos. Pode ser **dados** (troca informação),
**infra** (precisa do outro para funcionar) ou **para** (se o outro parar, este
para ou degrada).

**Sistema fora do inventário**:
O outro lado de uma ligação que não é ativo do inventário: o nome digitado na ficha
(`dependencia.destino_externo`). A tela "Ligações sem cadastro" junta os citados por nome
normalizado; quando um ativo com esse nome é registrado, ele sai da lista. A rota
(`/api/dependencias/nao-cadastradas`) e o título da tela seguem o nome do pedido aprovado.
_Evite_: sistema não cadastrado (nos nomes do código), sombra

**Mesmo sistema (juntar nomes)**:
A decisão do superusuário de que um nome fora do inventário é o mesmo sistema que outro, o
**principal** (`mesmo_sistema`). Só agrupa na tela "Ligações sem cadastro"; o texto das fichas
fica. Cada decisão é uma **junção** (`/juncoes`); separar desfaz a junção sem apagar a decisão.
_Evite_: mesclar, fundir (o texto não muda), vínculo

**Simulação de parada (Impacto)**:
O que para, o que degrada e quais funções de negócio são afetadas se um ativo
parar. Segue as dependências de infra e de parada, em níveis.

**Função de negócio**:
Uma das funções do Mapa de funções (115 em 9 divisões em dez/2026, editáveis na
Organização), agrupadas em blocos; cada uma é uma caixa do Mapa de Capabilities.
O ativo diz quais funções de negócio sustenta. Na tela: **Para que serve (funções
de negócio)**. No Mapa de funções, a função é a **subdivisão**.
_Evite_: função do mapa de processos, função vinculada, capability (só no nome
da tela), processo

**Mapa de funções / Divisão / Subdivisão**:
O catálogo das funções de negócio, editado na aba "Mapa de funções" da
Organização por quem administra dicionários. A **divisão** é o bloco
(`bloco_de_capability`); a **subdivisão** é a função de negócio (`funcao`). Para
excluir uma subdivisão com ativos, cada ativo é **transferido** para outra.
_Evite_: capability (para o bloco), categoria

**Mapa de Capabilities / Tech for Business / Tech for Tech**:
As três lentes do inventário: para que serve (funções), quem usa e responde
(torres, N2, áreas) e tecnologia (onde roda, risco tecnológico, plataformas e
módulos).

**Avaliação**:
A cobertura do inventário pelas práticas do IT Score for I&O: que fração dos
ativos tem cada evidência.

**Base**:
Os ativos que contam nos números: situação Em uso, Em implantação ou Em
transição / descontinuação. Todo número de todas as telas sai da mesma base.

## Quem responde

**Torre**, **N2**:
A organização da TI: a torre tem um ou mais líderes; o N2 é a equipe de sustentação
dentro da torre, e tem um Responsável do N2.

**Responsável do N2**:
Quem responde pelo N2: o campo `n2.owner`, texto livre, que não dá permissão. Fora da TI,
vale como proposta de responsável técnico. Na tela, "N2 da torre e Responsável do N2". O
nome do campo na API (`owner`) não muda.
_Evite_: owner do N2, Owner (sozinho)

**Líder da torre**:
Uma pessoa que lidera a torre, cadastrada na estrutura (`lider_da_torre`). A torre pode ter
mais de um, e o ativo registra qual deles responde por ele. Não dá permissão.
_Evite_: gestor da torre (é o papel de acesso), líder da TI (é a caixa do topo do organograma)

**Torre dos BPs**:
A torre cadastrada que o superusuário marca como a dos Business Partners (`torre.business_partners`).
Só uma por vez: marcar outra tira a marca da que a tinha, sem migrar dado. Os itens dela (`n2`) são
lidos como BPs, não como N2. Ela pode ter líder (na Aegea, o líder da TI) e recebe ativos: neles o
BP toma o lugar do N2, gravado em `ativo.n2_id`, e o BP de negócio não se aplica.
_Evite_: grupo dos Business Partners (era a torre criada sozinha, que não existe mais)

**BP**:
Um item da torre dos BPs. É o mesmo registro que o N2 é nas outras torres, lido com outro nome.
Cadastra-se em "Cadastrar BP" (`POST /api/organizacao/business-partners`).

**BP de negócio**:
O BP que atende a área de um ativo de outra torre: um item da torre dos BPs (`ativo.bp_n2_id`).
Pode não se aplicar, e a ficha marca isso. Se a torre dos BPs muda, o valor gravado fica e é lido
como sem resposta, até alguém completar.

**Owner do ativo**:
A pessoa do campo "Owner" do ativo (`ativo.owner_id`), com qualquer perfil de conta. Segue a
mesma regra do responsável técnico: é escolhida entre as pessoas cadastradas ou digitada
(nome, e-mail opcional), e a digitada entra no cadastro de pessoas. Edita aquele ativo e
aprova o selo uma fonte só por pessoa: se ela está ligada a uma conta (`pessoa.usuario_id`), só essa
conta; se não, a conta cujo e-mail de login é o e-mail dela, sem diferença de caixa, e nesse primeiro
casamento a ligação é gravada, para trocar o e-mail da conta não levar o direito; a conta que entra depois com esse e-mail já edita, sem receber
o perfil Owner. Pessoa sem e-mail nem conta não dá edição a ninguém: só o superusuário edita,
e a ficha avisa (P137). Quem tem o perfil Owner e registra vira o Owner do ativo novo; o
superusuário que registra escolhe ou digita o Owner; depois, só o superusuário troca. A
ligação é pelo e-mail de login ou pela conta, nunca pelo nome (P106). Na tela, "Owner". O
"Owner da aplicação" do protótipo HTML é o mesmo campo.
_Evite_: dono (para a pessoa), owner do N2 (é o Responsável do N2), Owner do registro (é o
mesmo campo), perfil Owner (é o perfil de acesso)

**Responsável técnico**:
A pessoa da TI que responde pelo ativo. Nos ativos geridos fora da TI, é o
ponto focal da TI para cadastro, acessos e segurança. É informação: não dá edição nem
aprova o selo.

**Responsável de negócio**:
Quem responde pelo ativo do lado da área que usa: define criticidade, funções e
tolerância à parada. É informação: não dá edição nem aprova o selo.

**Família do produto**:
O nome que agrupa as instâncias e versões do mesmo produto ("SAP S/4 HANA"), dito por quem
registra. Não muda a classificação.

**Canal de acesso**:
Por onde se pede acesso ou suporte ao ativo: o ServiceNow, com o código na CMDB, ou outro
canal, descrito em texto. Na tela, "Como pedir acesso ou suporte". O link do item no
catálogo de serviços continua opcional, e o rótulo dele é "Link para pedir acesso ou
suporte".

**Rótulos dos campos**:
Em toda tela e mensagem: **Status** (`situacao`; o CONTEXT diz "situação" ao falar da Base),
**Descrição** (`descricao`), **Tipo declarado** (`natureza_declarada`, a natureza que quem
registra diz; não é a Natureza calculada), **Tolerância à parada** (`tolerancia`). Onde roda
usa os rótulos do dicionário `hospedagem`: "Assinatura Azure da Aegea", "Data center próprio",
"SaaS do fornecedor", "Unidades operacionais" e "Sem resposta". O valor "Não sei" de "Quem
mantém" de uma integração aparece como "Não informado".
_Evite_: O que faz, Situação (no rótulo), Tempo limite de parada, Natureza do ativo, Nuvem
Aegea, On-prem

**Área usuária**:
A área da Aegea que usava o ativo. Podia haver várias. Na tela, era **Quem usa (áreas)**.
É quem trabalha dentro do ativo, não para que ele serve (ver Função de negócio).
Saiu do sistema e da API: os vínculos antigos ficam guardados em `ativo_area`, sem tela nem regra que os use.

**Usuário**:
Quem entra no portal pelo SSO. Nem todo usuário responde por um ativo.
_Evite_: conta, login

**Pessoa**:
Quem responde por ativos: uma só, escolhida do cadastro ou do diretório, com e-mail; nunca um
nome digitado. Pode nunca entrar no portal; quando entra, fica ligada ao usuário dela. Um
nome que parece de várias pessoas ("Ana e Bia", "Ana, Bia") ganha um aviso que não bloqueia;
equipe ou empresa vai em "Quem dá suporte".
_Evite_: colaborador

**Perfil**:
O conjunto de bandeiras concedido a um usuário pelo superusuário: **superusuário** (vê e
edita tudo, inclusive acessos e perfis), **perfil Owner** (registra ativos e edita aqueles de
que é o Owner do ativo) ou **comum** (só lê). Na tabela, `papel`. Os papéis antigos
(leitura, responsável, gestor de torre, levantamento, arquitetura, catálogo,
plataforma) estão inativos.
_Evite_: papel (na fala), role

**Bandeira**:
Uma permissão do perfil, como administrar acessos. As regras leem a bandeira, nunca o nome do perfil.
_Evite_: role, flag

**Escopo**:
As torres em que um usuário podia escrever. Guardado, sem uso: quem escreve num ativo é
o Owner dele ou o superusuário.
_Evite_: alcance

**Substituir** (nas dependências):
O que o `PUT` das dependências troca do que a ficha declarou: `tudo` (as ligações dos três tipos, as funções afetadas e as marcas) ou `dados` (só as ligações de dados e a marca "não troca dados").
_Evite_: escopo (são as torres de quem escreve), parte

## O Inventário de Agentes de IA

Um módulo à parte: agente de IA **não é ativo**, não tem ficha de ativo, selo nem owner. A
especificação está em `docs/handoff/inventario-ia/`.

**Agente de IA**:
Assistente de IA registrado no tenant do Microsoft 365 (Agent Builder, Copilot Studio,
SharePoint, catálogo) ou visto nos relatórios de uso e de consumo.
_Evite_: bot, robô (robô é RPA, fora do escopo), ativo

**Item do inventário de IA**:
Uma linha da lista: um agente ou um fluxo do Power Automate que consumiu créditos. A chave é a
`chave_item`, estável entre importações.
_Evite_: registro, ativo

**Origem do item**:
`tenant` (criado por usuário do tenant), `catalogo` (Microsoft ou terceiros) ou `fora_inventario`
(só aparece nos relatórios). Não confundir com a Origem de um valor da ficha.

**Importação de agentes**:
Um export enviado pela página Arquivos, com tipo detectado pelo cabeçalho, estado e original no
Blob. Há no máximo uma **importação ativa** por tipo, e as telas só leem as ativas.
_Evite_: carga, upload (sozinho), importação da varredura (é outra coisa)

**Data de referência**:
O dia em que o export foi tirado. Os cálculos de tempo do módulo partem da data de referência do
inventário ativo, nunca da data de hoje.

**Recorte (critério C)**:
`confirmado` ou `recortado`. O critério C, do painel Base360, confirma o agente que tem ao mesmo
tempo evidência de ambiente do tenant e de criação interna; sem o arquivo do Base360, vale a regra
simplificada.

**Alerta de governança**:
Uma regra que marca um item do inventário de IA (sem dono, consumo alto, sem uso…). Só existe
neste módulo; nos ativos, o nome é Divergência.

**Responsável do agente**:
O e-mail atribuído pela Governança no portal ou, na falta, o dono que o arquivo traz. Não dá
permissão nenhuma no portal.
_Evite_: owner, dono (na tela, "Sem dono" é o nome do alerta)

**Créditos**:
A unidade de consumo do Copilot Studio: faturados são cobrados; não faturados, consumidos sem
cobrança.
