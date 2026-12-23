# Regras de negócio

**Este é o documento principal.** Cada seção diz a regra, onde ela mora no
back e o critério de aceite (`[ ]`). A referência de comportamento é o
protótipo v55: o nome da função dele vem entre colchetes, por exemplo
[`regNat`], e o código está em `referencias/regras-do-prototipo.js`.

Todas as regras desta página são **funções puras em `app/dominio/`**.

---

## 0. Princípios

1. **Formulário, não descoberta.** O servidor nunca cria resposta que uma
   pessoa não deu. As exceções são os derivados da §6, e eles ficam marcados.
2. **A classificação nasce no registro.** Depois dele, só muda por
   reclassificação (§10), que vale na hora.
3. **Tecnologia tem um caminho só: o Catálogo** (§11). O inventário guarda
   ativos.
4. **Uma base só para todos os números** (§13).
5. **"Não sei" é resposta.** Ele é guardado como `nao_sei` e nunca vira vazio.
6. **O servidor devolve dado, não HTML.** Mensagens de divergência, motivo de
   quebra do selo e explicação do funil saem como campos estruturados mais um
   texto simples. Quem estiliza (negrito, fonte da evidência) é o front. O
   protótipo monta HTML nessas frases; o back não.
7. **Quem altera um ativo é o Owner dele ou o superusuário** (`PERFIS-E-PERMISSOES.md`
   §2, P106). O Owner do ativo é o usuário com o perfil Owner, concedido pelo
   superusuário, que está no campo Owner do ativo (`owner_id`, pela conta ligada à
   pessoa), com a conta em vigor (ativa, papel ativo, acesso não vencido). Vale na hora
   (13/12/2026): a conta que recebe o perfil, ou que entra e é ligada pelo e-mail, edita os
   ativos em que a pessoa dela já está em `owner_id`. Os responsáveis técnico e de negócio
   são informação e não dão edição nem aprovam o selo; o comum só lê. O Owner escolhe para o próprio ativo entradas que já existem; criar ou editar o
   que é global (vocabulários, catálogo, radar, organização) e trocar o Owner é do
   superusuário.

O registro em fluxo único (`registro-unico/`) troca a **forma** de registrar, não as regras
desta página: onde o pacote dele discordar daqui, vale o que está aqui e no código, e a
divergência está na série `RU-P` de `PENDENCIAS.md`. O registro é **um passo só**: o ativo, a
paisagem, as respostas e as ligações gravam juntos ou nada grava, cada bloco com a regra e a
frase da sua edição na ficha.

---

## 1. Identificação do ativo (passo 1 do registro) [`regOk('ident')`, `tecHits`, `normNome`]

| Regra | Resultado |
|---|---|
| nome com 2+ caracteres, descrição ("o que faz") com 5+ | senão 422: "Preencha nome, o que ele faz e quem está registrando." |
| quem registra | vem da sessão (`UsuarioAtual`). O protótipo pede o nome porque não tem login |
| **nome normalizado igual ao de outro ativo** | 409: "Já existe um ativo com este nome. Abra a ficha existente ou diferencie o nome (ex.: unidade ou ambiente)." |
| nome parecido com o de outro ativo (trigrama, `pg_trgm`) | só aviso, na rota de pré-checagem: "Já existe no inventário: …" |
| nome igual ou parecido com o de um sistema fora do inventário já citado em ligações declaradas (CA-427) | só aviso, na mesma pré-checagem: "N ativos já citam este sistema", com o nome e quantos ativos distintos o citam, até 5: o do nome igual primeiro, depois os mais citados |
| nome que parece tecnologia | aviso **e** bloqueio, a não ser que venha `instancia_propria = true` |
| **situação** | o registro pergunta o status, com os 4 do protótipo HTML (Rodada AL, Q1): `em-uso` "Em uso", `implementacao` "Em implantação", `substituicao` "Em transição / descontinuação" e `desativado` "Desativado". O campo é opcional na entrada (padrão `em-uso`); `confirmar` ou outro valor → 422 "Escolha o status entre as opções da lista.". Registrar como Desativado grava o mesmo evento `desativado` da desativação (§11), sem motivo nem substituto |

### 1.1 O que o registro novo exige além da classificação (Rodada AL, AL-2)

O `POST /api/ativos` recusa com 422 o registro sem algum destes dados e devolve **todas** as
faltas, na ordem do modal, cada uma com o campo da API (`dominio/dados_do_registro.faltas_do_registro`,
FN-1): `{detalhe, campo}` da primeira e, com mais de uma, `faltas: [{campo, detalhe}]`.
`POST /api/registro/faltas` devolve as mesmas faltas para o mesmo corpo, sem gravar. Cada dado
da lista do "Não sei" (§6.4) vale respondido com o valor **ou** com a marca "Não sei".
A exigência vale só para o registro pela rota: os ativos que já existem e os da carga
não são cobrados aqui, e a falta deles aparece na completude (§5.3). A edição pelo modal
(`PUT /api/ativos/{id}/registro`) não cobra o que já faltava: grava o que mudou, e o que falta
segue na completude da ficha (CA-439). Ela só recusa a falta que cria: o obrigatório que estava
respondido e o pedido deixa sem resposta, ou o que passa a se aplicar pelo que o pedido muda. A pré-checagem da edição lista todas as faltas.

| Dado | Regra | Frase |
|---|---|---|
| Família do produto | sempre; 2 a 200 caracteres | "Informe a família do produto ou marque Não sei." |
| Tipo declarado | sempre (FN-1: antes só a tela exigia) | "Escolha o tipo declarado ou marque Não sei." |
| Fornecedor | sempre (`respostas_do_registro.fornecedor`) | "Informe o fornecedor ou marque Não sei." |
| Torre | sempre (substitui a P14, que deixava a torre opcional). A torre em "Não sei" dispensa o líder e o N2 (D7) | "Escolha a torre ou marque Não sei." |
| Líder da torre | quando a torre tem líder cadastrado, mesmo um só (a tela preenche o único; o servidor não escolhe); o líder de outra torre, ou um que já foi substituído, → 422. Torre sem líder cadastrado não pede (P101). Cada torre tem **um** líder, uma pessoa do cadastro, que a edição da torre define e que substitui o anterior: o anterior sai de vigor sem ser apagado, os ativos dele passam ao novo e o histórico guarda o nome de antes (CA-284). A torre que já tinha mais de um líder fica com todos até alguém escolher: o sistema não escolhe e nada se perde, a tela pede a escolha e o `relatorio_de_lideres` a lista; a troca de líder resolve. A torre com líder substituído no histórico de algum ativo não se apaga (desativa-se) | "Escolha o líder da torre ou marque Não sei." |
| N2 da torre | quando a torre tem N2. Na **torre dos BPs** (a torre marcada, CA-355 a CA-358) o BP toma o lugar do N2, no mesmo campo `n2_id` e com o "Não sei" do N2; o texto diz BP | "Escolha o N2 da torre ou marque Não sei." / na torre dos BPs, "Escolha o BP da torre ou marque Não sei." |
| Owner | sempre. Quem tem o perfil Owner é o Owner (abaixo); o superusuário escolhe uma pessoa cadastrada (`owner_id`) ou a digita (`owner_informado: {nome, email?}`), pela mesma regra do responsável técnico (D20 revista): com e-mail, usa a pessoa desse e-mail (sem caixa) ou a cadastra; sem e-mail, usa a pessoa sem e-mail de mesmo nome (sem acento nem caixa) ou a cadastra, e dois homônimos sem e-mail é 422. Pessoa que não existe → 422 no campo `owner`; os dois juntos → 422. Sem e-mail nem conta, só o superusuário edita o ativo, e a ficha avisa (P137). Não aceita "Não sei" (D6) | "Escolha o Owner do ativo." |
| Responsável técnico | sempre (D14, FN-1: substitui a regra da AL-2, em que era opcional); uma pessoa da lista, ou digitada pelo nome com e-mail opcional (D20-rev, 15/12/2026): a digitada entra no cadastro de pessoas, reaproveitando quem tem o mesmo e-mail ou, sem e-mail, o mesmo nome sem e-mail | "Escolha o responsável técnico ou marque Não sei." |
| BP de negócio | um item da torre dos BPs, "não se aplica" ou "Não sei": os três se excluem. Vale em ativo de qualquer torre, a dos BPs inclusive (CA-362, decisão do dono do produto: sempre há exceções); na torre dos BPs o BP do lugar do N2 segue obrigatório. Vazio ou sem resposta é só pendência da ficha e da completude, nunca falta que barra o registro ou a edição. O valor gravado que aponta para item de torre que deixou de ser a dos BPs não se apaga, mas é lido como sem resposta (pendência a completar), e volta a valer se a torre for marcada de novo; trocar a marca nunca é bloqueado | nenhuma: é só pendência |
| Responsável de negócio | uma pessoa (da lista ou digitada, como o técnico: D20-rev), "não se aplica" ou "Não sei": os três se excluem | "Escolha o responsável de negócio, marque que não se aplica ou marque Não sei." |
| Criticidade e tolerância à parada | sempre (FN-1). Com "Não sei" na criticidade, a proposta da triagem não ocupa o lugar | "Escolha a criticidade ou marque Não sei." / "Escolha a tolerância à parada ou marque Não sei." |
| Funções de negócio | fora do componente técnico | "Escolha ao menos uma função de negócio no Mapa de Capabilities ou marque Não sei." |
| Modelo de gestão | fora do componente técnico. `modelo_gestao = "ns"` é o "Não sei": o ativo nasce na fila de classificação, sem gestão (D16) | "Escolha o modelo de gestão ou marque Não sei." |
| Empresa terceira | quando a o2 é uma das opções do registro que não é "Equipe interna da Aegea"; vai no complemento da o2 | "Informe qual empresa terceira dá suporte ou marque Não sei." |
| Canal de acesso | `servicenow` ou `outros`; o texto do outro canal é opcional, como no protótipo | "Diga como pedir acesso ou suporte, pelo ServiceNow ou por outro canal, ou marque Não sei." |
| Onde roda | quando não é herdado do sistema principal (`dentro` = sim) ou da plataforma (`ferramenta_id`, que, quando não vale, já é 422); "a confirmar" não é resposta e é 422. A herança vence a marca "Não sei" | "Diga onde ele roda ou marque Não sei." |

Escolher e marcar "não se aplica" ao mesmo tempo → 422. Registra só quem tem o perfil
Owner ou é superusuário (bandeira `registra_ativo`); o comum recebe 403. Quem tem o perfil
Owner registra em nome próprio (P106, 13/12/2026): o Owner do ativo novo é a pessoa da conta
dele, cadastrada ou ligada pelo e-mail se ainda não houver; `owner_id` omitido ou igual ao
dele é aceito, e outro → 422 "Quem tem o perfil Owner registra o ativo em seu próprio nome.
Para outro Owner, peça a troca a um superusuário.". O superusuário escolhe o Owner na lista
(pode ser ele mesmo), e sem `owner_id` → 422. O técnico e o negócio só são gravados se
vierem no corpo (a P94 perdeu o objeto). Toda recusa de pessoa diz o campo
(`responsavel_tecnico`, `responsavel_negocio`, `owner`, `bp`), também o e-mail inválido do responsável digitado (C.2). O link de acesso continua opcional. As
tecnologias de base em texto livre são gravadas e não mudam o Catálogo. O tipo declarado
(`natureza_declarada`) é gravado como veio e só muda a classificação pela escolha abaixo; na
edição, ele vale como em "A natureza do campo vale na edição", logo abaixo.

**A natureza do campo vale na edição (CA-446, decisão do dono de 19/12/2026).** Na edição do
registro (`PUT /api/ativos/{id}/registro` e a pré-checagem), o tipo declarado enviado que é do
dicionário e difere da natureza atual do ativo muda a classificação. Igual à atual, vazio ou em
"Não sei", ele só é gravado no campo. A natureza das respostas vem da régua do pedido, ou da
gravada. Sem régua que dê uma natureza (incompleta, como no ativo da fila vindo da carga), vale a
do campo, direto. Com a régua dando a mesma, vale a classificação da régua, sem pergunta. Com a
régua dando outra, o tipo informado da escolha abaixo é o do campo, e o envio sem a escolha a
pede antes de qualquer outra falta, que depende dela. A natureza do campo é
gravada pela regra da reclassificação só pela natureza (§10): o principal é o `pai` da régua
enviada com `dentro = sim`, ou o que o ativo já tem; módulo ou extensão sem principal é falta no
campo `respostas_do_registro` ("Escolha o sistema principal."), sem adivinhar. A camada sai da
natureza nova; a gestão e o produto digital seguem a edição; a triagem não é exigida (CA-447).
O selo quebra fora da fila, e o ativo da fila sai dela com natureza e gestão (CA-445). A escolha
que o campo abriu vai ao histórico mesmo quando valem as respostas de antes. A planilha de ativos
não pergunta: nela, o tipo declarado só é gravado no campo.

**Escolher o tipo ao gravar (CA-442 a CA-445, decisão do dono do produto).** Quando o tipo que
a régua dá (a natureza calculada) existe e difere do **tipo informado** (no registro novo, o
declarado; na edição, o do campo, quando ele muda a natureza, ou o que a ficha tem, e então só
quando o pedido manda a régua), o envio pede a escolha `natureza_que_vale`: sem ela, 422
com o campo `natureza_que_vale` e `natureza_a_escolher` (os dois tipos, código e nome), para a tela
perguntar "Pelas respostas o tipo é X; você deu Y. Qual vale?". As pré-checagens devolvem a
mesma `natureza_a_escolher` antes do envio. Sem um dos dois tipos (régua em "Não sei", tipo
declarado vazio ou em "Não sei", ativo sem tipo) não há divergência. `respostas` aplica a
classificação inteira das respostas. `informado` mantém o tipo: na edição, o ativo fica com o
tipo, o principal, o subtipo, o "parte de" e a camada que tem; no registro novo, vale o
declarado com o principal da régua (módulo e extensão; a extensão tira o subtipo de quem fez a
parte) e a camada do tipo, e o que o tipo pede e as respostas não dão é 422 no campo
`natureza_que_vale`, sem adivinhar. A gestão, o produto digital e a profundidade seguem as
respostas, e as respostas ficam como vieram. O histórico ganha o evento `natureza_escolhida` com os
dois tipos, a escolha, quem e quando. A planilha não pergunta: vale o das respostas. Na edição
(`PUT /api/ativos/{id}/registro`), a régua (inteira, sem o fornecedor, que segue no campo
próprio), a gestão, o produto digital e a triagem são editáveis e recalculam a classificação
pela regra de sempre (§2); o que o pedido não manda vem do gravado. Mudou a classificação: o
ativo na fila conclui a classificação e sai dela quando ficam o tipo e a gestão (CA-445); fora
da fila, é uma reclassificação (§10), com o selo quebrado. Mandar o que já está gravado não
muda nada. Os derivados (`natureza`, `pai_id`, `profundidade`, `camada_arquitetura`) seguem
recusados no corpo.

**Nome normalizado:** sem acento (NFD sem marcas), minúsculo, espaços
colapsados e aparados. Fica numa coluna gerada com índice único, e é ela que
impede o duplicado também sob concorrência.

**Parece tecnologia** quando o nome:

- tem 3+ caracteres;
- não é nome exato de ativo;
- **não** contém palavra de ativo (robô, robo, bot, chatbot, portal, app,
  aplicativo, sistema, painel, dashboard, fluxo, automação, integração,
  serviço, api, site, módulo, relatório);
- casa com um produto ou nome do catálogo ou com um termo genérico
  (windows server, sql server, oracle database, postgresql, mysql, red hat,
  rhel, linux, ubuntu, .net, java, python, php, node, angular, react, hana,
  tomcat, jboss, iis, apache, nginx, kubernetes, docker).

Para nome curto (até 4 palavras), basta conter o produto. Para termo genérico,
é preciso igualdade, prefixo, ou nome curto que contenha o termo **e** um
dígito.

A lista de termos genéricos é um dicionário em tabela, não uma constante.

- [ ] "SQL Server 2019" avisa e bloqueia; com `instancia_propria` registra.
- [ ] "Robô de cobrança em Python 3", "Portal Java do Cliente", "App Leitura 2024" e "Oracle Field Services" **não** são tomados por tecnologia.
- [ ] "SAP S/4 HANA" já existente → 409 no registro e aviso na pré-checagem.
- [ ] Nome com `<img src=x onerror=…>` é gravado como texto e devolvido como texto.
- [ ] Nome de 160 caracteres é aceito (limite: 200).

---

## 2. Classificação (passo 2 do registro) [`regNat`, `regPossiveis`, `layerDe`]

### 2.1 As perguntas (`referencias/perguntas.json` → `registro.perguntas`)

| Chave | Pergunta | Valores |
|---|---|---|
| `campo` | Ele se comunica com equipamentos da operação? | `nao`, `usa`, `sinais`, `supervisorio`, `ns` |
| `dentro` | Ele roda dentro de outro sistema? | `nao`, `sim`, `ns` |
| `pai` | (se `dentro = sim`) qual é o sistema principal | id de ativo |
| `quemDentro` | Quem fabricou esta parte? | `mesmo`, `outro`, `aegea`, `ns` |
| `uso` | Qual é o papel principal dele? | `e` sistema de trabalho, `f` canal, `d` dados, `a` automação sem operador, `b` serviço usado por outros sistemas, `g` infraestrutura e identidade, `c` segurança, `ns` |
| `quem` | Quem construiu este ativo? | `fornecedor`, `ti`, `fabrica`, `area`, `livre`, `ns` |
| `fornecedor` | (texto livre) nome do fornecedor | — |

### 2.2 A regra, na ordem de prioridade (não na ordem da tela)

```
1. campo ∈ {sinais, supervisorio}              → automacao_to
   campo = ns                                  → fila ("se conversa com equipamentos de campo")
2. dentro = sim:
     quemDentro = mesmo                        → modulo (pai)
     quemDentro = outro                        → extensao (pai, subtipo terceiro)
     quemDentro = aegea e pai é desenvolvida   → desenvolvida (parte_de = pai)
     quemDentro = aegea                        → extensao (pai, subtipo aegea)
     quemDentro = ns                           → fila
   dentro = ns                                 → fila
3. uso ∈ {b, c, g}                             → componente
   uso = d                                     → dados
   uso = ns                                    → fila
4. quem = ns                                   → fila
   construído pela Aegea = quem ∈ {ti, area, fabrica}
   uso = a:  Aegea → automacao;   senão → produto_mercado
   uso e|f:  Aegea → desenvolvida; senão → produto_mercado
```

Cada resultado traz um `porque` em texto simples ("roda dentro do sistema
principal e é do mesmo fabricante"), que a tela de resumo mostra.

**Na tela, uma pergunta por vez, nesta mesma ordem** (README de refinamento de
campos, PR 4): campo, dentro, sistema principal, quem fez esta parte, uso,
quem construiu. A pergunta some quando as anteriores já decidem (por exemplo,
"quem construiu" não aparece para componente e dados). "Não sei" não encerra a
sequência: as seguintes ainda são perguntadas, para a fila saber tudo o que
falta. O rodapé cobra a pergunta da tela. O nome do fornecedor aparece com
`quem` = `fornecedor` ou `fabrica` e na extensão de terceiro. Na automação
operacional (TO) e nos dados, que pulam "quem construiu", ele vem como
**"Fornecedor (opcional)"** no fim da Natureza (ajustes pós-teste, B7). Vai em
`respostas_do_registro.fornecedor`, e a `o4` o reaproveita como nos demais.

**Pergunta faltando** devolve `falta` (o passo não avança). **"Não sei"**
devolve `confirmar` e o registro conclui: o ativo nasce **sem natureza**, entra
na fila de classificação (§9) e recebe ficha Básica.

### 2.3 O funil [`regPossiveis`]

A cada resposta, o servidor devolve quantas e quais das 8 naturezas ainda são
possíveis. A conta: para cada pergunta sem resposta (ou com `ns`), todos os
valores do domínio; aplica-se a regra 2.2 a todas as combinações; o conjunto
dos resultados é o que ainda é possível. Para `pai`, tente um ativo
desenvolvido e um de mercado.

Junto, o funil diz **qual resposta descartou** quais naturezas, comparando com
o conjunto anterior.

Isso é cálculo puro, sem banco. A rota (§API `POST /api/registro/funil`)
existe para o front não duplicar a regra.

- [ ] As 2.400 combinações de respostas dão a natureza da tabela 2.2 (teste de propriedade).
- [ ] 786 combinações com "Não sei" mandam para a fila.
- [ ] O funil só estreita: o conjunto nunca cresce quando se responde mais uma pergunta.
- [ ] O funil nunca descarta a natureza que vai ser a final.

### 2.4 Camada de arquitetura [`layerDe`]

| Natureza | Camada |
|---|---|
| `automacao_to` | `to` |
| `dados` | `dados` |
| `automacao` | `integ` |
| `modulo`, `extensao`, ou desenvolvida com `parte_de` | a camada do pai |
| `componente` | uso `b` → `integ`; `g` → `infra`; `c` → `seg` |
| demais | uso `a` → `integ`; `f` → `front`; `e` → `app` |

- [ ] Toda classificação concluída tem uma camada válida entre `front`, `app`, `integ`, `dados`, `to`, `infra`, `seg`.

---

## 3. Modelo de gestão (passo 3) e alcance (passo 4)

**Gestão:** um dos quatro códigos (`ti`, `compartilhada`, `fornecedor`,
`isolada`), obrigatório para avançar. Sem gestão, o ativo fica na fila.
O **componente técnico é sempre `ti`**: o passo não aparece, e o servidor grava
`ti` mesmo que venha outro valor. O módulo **escolhe** a gestão como os demais
(decisão do dono do produto em 17/11/2026, contra o README, que pedia herdar do
pai). Os ajustes pós-teste (B3) pediram de novo pular o passo; o dono do produto
manteve a decisão de 17/11 em 18/11/2026 (P32).

**Alcance** (README de refinamento de campos, PR 4):

| Campo | Para quem |
|---|---|
| Quem usa: áreas | ninguém: saiu do sistema e da API (dezembro de 2026); os vínculos que já existem ficam guardados em `ativo_area` |
| **Sistemas que usam o componente** | só componente. Cada sistema escolhido ganha uma ligação de infraestrutura *componente → sistema* (`fonte = registro:componente`), que alimenta a simulação de parada. Para outra natureza → 422 |
| Para que serve: funções de negócio (ao menos uma) | todos, menos componente |
| **Ferramenta** | automação, dados e desenvolvida com `quem` = `area` (low-code). É um ativo do inventário (a plataforma): a escolha grava a ligação *plataforma → ativo* (`fonte = registro:ferramenta`), que vale para a herança (§6.1.1) como a `a3`. Para outra natureza → 422 |
| Onde roda | não se pergunta no módulo e na extensão (herdam do principal) nem na automação, nos dados e no low-code com ferramenta (vêm da plataforma). Com ferramenta, o ativo nasce com o onde roda da plataforma; mandar `hospedagens` junto → 422. **Com a ferramenta em branco**, "Onde ele roda?" aparece logo abaixo dela, na mesma tela, e grava a hospedagem (ajustes pós-teste, B5) |
| **Produto digital** | uma pergunta, `produto` = `sim`/`nao`: "É gerido como produto digital, com uma pessoa que decide as prioridades?". Só para `desenvolvida`, onde é obrigatória |

O ativo é **produto digital** quando `produto = sim`. Isso libera as perguntas
`p1` e `p2`. As três respostas de antes (`po`, `backlog`, `metrica`) ficam
gravadas: a migration `0021` acrescenta `produto = sim` onde as três eram "sim"
(e `nao` onde as três foram respondidas com algum "não"), e um pedido de
reclassificação gravado antes da mudança ainda vale pelas três.

**Prévia da ficha:** a rota da profundidade recebe o contexto do registro
(respostas, gestão, onde roda, ferramenta) e devolve quantos campos da Camada 1
contam (os sete da §5.1 que se aplicam) e quantas perguntas obrigatórias o
ativo terá, em vez de um texto fixo.

**Ponto focal e aprovador:** nos ativos geridos fora da TI (`fornecedor`,
`isolada`), o responsável técnico é o ponto focal da TI. O **aprovador do selo é o
Owner do ativo** em qualquer gestão [`aprovador`] (§12.1, P106).

---

## 4. Profundidade (passo 5) [`depthFor`]

**A profundidade é só um dado gravado** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89). Ela não decide o que se pergunta (§5.2),
a completude (§5.3), a pendência, o prazo do selo (§12.2) nem nenhuma regra de criticidade:
todo ativo responde o mesmo, o que o modal de registro pergunta. O modal deixa de mostrar a
"Profundidade prevista" (Rodada AL, Q11); `POST /api/registro/profundidade` continua no
contrato até a rodada 2. O cálculo abaixo continua
gravando a profundidade, e a elevação pela criticidade continua gravando o evento, até a
rodada 2 tirar a profundidade das telas, dos filtros e do contrato.

Quatro respostas (`sim`, `nao`, `nao_sei`). A profundidade conta os "sim":

| "sim" | Profundidade |
|---|---|
| 0 ou 1 | `basica` |
| 2 | `intermediaria` |
| 3 ou 4 | `profunda` |

**Profundidade mínima** (README de refinamento de campos, PR 5, §6.2):

- pergunta 1 (processo crítico) = `sim` → no mínimo `intermediaria`;
- criticidade `Alta` ou `Crítica` numa ficha `basica` → sobe **sozinha** para
  `intermediaria` ao salvar a criticidade, com o evento "Profundidade elevada para
  Intermediária pela criticidade Alta" no histórico. **Nunca desce sozinha**: para
  descer, só por reclassificação. Para a base que já existia:
  `python -m app.comandos.elevar_profundidade_pela_criticidade --simular` lista, e
  sem a opção aplica (o mesmo evento em cada ficha).

**"Não sei" conta como "não".** O protótipo funciona assim, e isso pode
subestimar a profundidade. Está em `PENDENCIAS.md`: implemente atrás de uma
função única (`profundidade.contar_sim`), para a decisão mudar em um lugar só.

Cada resposta guarda a **origem**:

- `declarada`: a pessoa respondeu;
- `confirmada`: confirmou uma proposta;
- `padrao`: valor da carga, nunca respondido;
- `alterada`: corrigida depois.

Toda triagem nova é **versionada**: a anterior vai para o histórico, nunca é
sobrescrita.

- [ ] As 81 combinações de sim/não/não sei dão a profundidade da tabela, com o mínimo da pergunta 1.
- [ ] 1 sim fora da pergunta 1 + 3 "não sei" → básica; 4 "não sei" → básica.

---

## 5. A ficha: o que se pergunta [`reqQs`, `naQ`, `naWhy`, `natMatch`, `optQs`]

### 5.1 Camada 1 — Paisagem (campos do ativo)

**Contam na completude seis campos, quando aplicáveis** (os do README de refinamento de
campos, PR 5, §6.1, e as funções de negócio, desde dezembro de 2026). As tecnologias de
base são o sétimo só com `TECNOLOGIAS_NA_COMPLETUDE=true`: o padrão é `false`, porque o modal
de registro não as pergunta (P89):

| Campo | Aplica-se |
|---|---|
| Responsável técnico | sempre (no gerido pelo negócio, é o ponto focal na TI) |
| Responsável de negócio | menos componente |
| Para que serve (funções de negócio) | menos componente |
| N2 da torre | sempre |
| Criticidade | sempre; a proposta da triagem (`derivada`) vale 0,5 |
| Tolerância à parada | sempre |
| Tecnologias de base | só com `TECNOLOGIAS_NA_COMPLETUDE=true` (padrão `false`); fora de "só SaaS"; não se aplica a módulo, extensão, dados e low-code (desenvolvida com `quem` = `area`) |

**Os dados do modal de registro** (Rodada AL, Q13) também contam, em todo sistema:
família, fornecedor, torre, owner do ativo, BP de negócio, canal de acesso, o líder da
torre (só quando a torre tem líder cadastrado) e a empresa terceira (só quando a o2 é
uma opção do registro que não é a equipe interna). A marca "não se aplica" vale como
respondido no BP e no responsável de negócio.

**Opcionais**, fora da completude e com a situação `opcional` (sem "Faltando"):
código na CMDB (`na` para `isolada`) e **como pedir acesso ou suporte**
(`ativo.acesso_suporte_url`, link `http(s)` do item no catálogo de serviços; outro
formato → 422).

O que **veio do registro** (o que faz, áreas, situação, funções, ferramenta da
automação) aparece só para edição: `ok` se preenchido, `opcional` se vazio, e **não
conta**. A exceção é **onde roda**, que **conta sempre** (Rodada AL): `confirmar` é
`falta` e vira pendência; qualquer outra resposta é `ok` e entra no total.

**Sem as caixas "Confirmo onde ele roda" e "Confirmo as funções":** salvar as funções
grava `funcoes_confirmadas = true` (o indicador "Funções de negócio confirmadas pelo
responsável" continua), e salvar onde roda grava `hospedagem_confirmada = true`. O
que o registro propôs continua `false` até alguém salvar.

Os quatro campos de triagem (natureza, plataforma-pai, gestão, triagem) **não
contam** na completude: eles são da classificação.

**Responsável técnico proposto** [`pfProposta`]: num ativo gerido fora da TI
sem responsável técnico, o Responsável do N2 (`n2.owner`) aparece como proposta (conta meio).

**Rótulos (FN-2, D17 a D19):** a completude, a quebra do selo e as mensagens usam os rótulos
do CONTEXT.md: "Descrição", "Status", "Tolerância à parada", "Como pedir acesso ou suporte"
(o canal), "Link para pedir acesso ou suporte" (o link do catálogo de serviços), "N2 da torre e
Responsável do N2". O código `confirmar` de onde roda e do status se chama "Sem resposta"
(0054), e o ativo sem natureza aparece "na fila de classificação". "A confirmar" não é mais
usado.

**Vários nomes numa pessoa (FN-2, C.3, D21):** `dominio/nome_de_pessoa.parece_varias_pessoas`
é verdadeiro quando o nome tem vírgula, ponto e vírgula ou barra entre dois trechos, ou " e "
entre duas palavras ("Silva e Souza Ltda" também, e o falso positivo é aceito). As sugestões
de pessoa e a ficha (`paisagem.parece_varias_pessoas`, com os campos) trazem o aviso, que não
bloqueia; nada é apagado, separado ou ganha e-mail. `python -m app.comandos.relatorio_de_pessoas`
lista, só lendo, as pessoas sem e-mail ou com vários nomes, com os ativos e os campos.

### 5.2 Camadas 2 a 5 — perguntas

São 48 perguntas, com estes campos em `perguntas.json → perguntas`:
`camada`, `nivel` (`intermediaria` ou `profunda`), `so_para_naturezas`,
`nao_se_aplica_a_naturezas`, `nao_se_aplica_a_gestoes`, `texto_por_gestao`,
`dica_por_gestao`, `dica_por_natureza`, `opcoes` e `tipo_resposta`.

**A ficha pergunta só o que o modal de registro pergunta** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89), igual em
qualquer profundidade e criticidade (`dominio/perguntas.PERGUNTAS_DO_REGISTRO`):

| Pergunta | No registro e na ficha |
|---|---|
| d1 (com quais sistemas troca dados) | obrigatória; respondida pelas ligações de dados ou por "não troca dados" |
| o2 (quem sustenta) | obrigatória |
| s4 (como as pessoas entram) | obrigatória |
| o3 (vencimento do contrato) | opcional |
| i8 (contingência) | opcional |
| i10 (documentação) | opcional (PENDENCIAS P113): o levantamento das documentações fica para a onda 2 |

Todas as outras são `retirada` (migration 0042), e um teste falha se uma pergunta com
destino `ficha` ficar fora dessa lista sem exceção aprovada. Esta regra substitui a do nível
pela profundidade (refinamento de campos, PR 2), a contagem de 9 e 22 gerais, as de
dependência opcionais na Básica e o "Crítico na Intermediária".

**Uma pergunta da lista é pedida ao ativo quando:**

1. ela está na lista acima;
2. **e** a natureza casa (`so_para_naturezas` vazio, ou contém a natureza; as
   pseudonaturezas são `ext_aegea` e `ext_terceiro` para extensão por
   subtipo, e `produto` para produto digital);
3. **e** ela não é dispensada:
   - pela gestão (`nao_se_aplica_a_gestoes`);
   - pela natureza (`nao_se_aplica_a_naturezas`, por exemplo: módulo herda da
     plataforma-pai contrato, licença e continuidade);
   - pelos dois casos de automação: `i6` é coberta por `a5`, e `s7` por `a4`.

A dispensa devolve o **motivo**, em texto.

**Refinamento de campos (README de 16/11/2026, PR 2):**

- **Destino.** Toda pergunta tem um destino: `ficha` (como acima), `restrita` (sai da
  ficha; só o superusuário lê e grava, e o back confere com 403) ou
  `retirada` (não se pergunta nem se mostra). Restrita e retirada **nunca** são
  obrigatórias nem opcionais, e as respostas já gravadas ficam no banco e no histórico.
  Restritas: d4, o6, s6, s8, t2, c3, e3, o9, o10 e i9, todas só do superusuário (0039;
  antes, Arquitetura e Plataforma, e a i9 só Plataforma).
  Retiradas: o7, i2, i12, i7, s5, b1, c2, e2. O histórico esconde a restrita de quem
  não a vê. **Desde a 0042** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89), ficam na ficha só d1, o2, o3, i8, i10 e s4; as outras,
  restritas incluídas, são `retirada`. As restritas guardam o `restrita_a`: o que já foi
  respondido continua visível só ao superusuário.
- **Dispensa por quem construiu e por hospedagem.** A ordem é gestão, natureza, quem
  (`respostas_do_registro.quem`) e hospedagem. o3 e o8 são dispensadas para `quem` em
  `ti`, `area` e `livre`. A hospedagem dispensa quando é a única do ativo (provisório,
  P25); nenhuma pergunta usa ainda.
- **Crítico na Intermediária: saiu** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89). A criticidade não muda o que se pergunta;
  a i5 é retirada, e a i8 é opcional para todos.
- **Sim/Não.** d5, o1, i10, i6, s7 e s9 são `sim_nao`. d5 ("Qual?") aceita um complemento,
  guardado só com "Sim". O "Sim" da i10 abre a documentação, link ou arquivo (abaixo).
- **Evidência** só em o3, o4, o8, i4, i5, i10 e i11 (`aceita_evidencia`). O arquivo vai ao Blob.
- **Documentação por link ou arquivo, com versões (decisão do dono do produto de 13/12/2026,
  PENDENCIAS P103, migrations 0045 e 0046).** Substitui "Documentação se anexa, não se linka"
  (17/11/2026, 0024). Com "Sim" na i10, a documentação é um link (http ou https, até 2048
  caracteres, sem usuário nem senha, a mesma regra de `acesso_suporte_url`) ou um arquivo
  (os tipos e o tamanho da evidência; o arquivo é uma evidência da i10). Cada envio é uma
  **versão** nova, numerada 1, 2, 3... por ativo; a de número mais alto é a atual, e
  atualizar pode trocar de link para arquivo e vice-versa. A versão não se altera nem se
  apaga. Quem envia é quem edita a ficha (superusuário ou Owner do ativo); quem lê o inventário vê e
  baixa todas as versões. A nova versão leva o número da atual que a pessoa viu
  (`versao_atual`); se outra entrou antes, é 409. O registro aceita o link junto
  (`documentacao_link`, só com "Sim", versão 1); o arquivo sobe logo depois do registro. Na
  ficha, o "Sim" sem versão continua aceito (ativos antigos), e responder "Não" não apaga
  versões: a ficha mostra a atual só com "Sim". O link antigo da 0024 continua no
  complemento (nenhuma resposta o apaga), e a 0046 o transformou em versão, com os arquivos
  já anexados à i10, em ordem de data. O complemento da i10 continua fechado em
  `PUT /respostas` (422): o link novo entra só pelas rotas da documentação. Pelo mesmo
  motivo, o anexo avulso (`POST .../evidencias`) recusa a i10 (422): nenhum arquivo da i10
  fica fora das versões. O link mostrado nunca traz usuário nem senha embutidos (o link
  antigo pode tê-los; o gravado fica, a leitura os corta), e o link novo com eles é recusado.
- **Faixas de custo (o9)**, sem sobreposição: até R$ 100 mil; acima de R$ 100 mil até R$ 500 mil;
  acima de R$ 500 mil até R$ 2 milhões; acima de R$ 2 milhões (decididas em 17/11/2026).
- **Ajustes da análise dos campos (17/11/2026, migration 0023).** t1 fica restrita
  (Arquitetura e Plataforma): o nome da unidade é infraestrutura crítica. **A 0026
  (ajustes pós-teste, B1, 18/11/2026) devolve a t1 à ficha**: ela é obrigatória na
  Intermediária da automação operacional (oráculo F); a t2 continua restrita. o6 sai e dá
  lugar a o9 (faixa de custo anual, em opções) e o10 (centro de custo), as duas restritas.
  a5 sai e dá lugar a a6 (quem percebe primeiro) e a7 (em quanto tempo), em opções. o5
  é `numero`: grava-se só o inteiro, sem o separador de milhar.
- **A retirada que era restrita continua restrita** no histórico e nas evidências:
  `restrita_a` fica guardado, e só o superusuário lê o que já foi respondido.
- A tabela completa das mudanças está na §3.2 do README; o catálogo em
  `referencias/perguntas.json` e na migration `0020_refinamento_das_perguntas.sql`.

**Na Básica nada muda** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89): ela pede o mesmo que as outras profundidades. A regra
antiga, em que d1, d2 e d3 eram opcionais na Básica, saiu com a d2 e a d3.

**O texto e a dica dependem da gestão e da natureza** (`texto_por_gestao`,
`dica_por_gestao`, `dica_por_natureza`). O servidor devolve a pergunta já
resolvida para aquele ativo: texto, dica, opções filtradas (§6.2) e motivo
quando dispensada.

**Quem responde cada camada muda com a gestão** [`whoOf`]:

- `ti`: o texto da camada;
- `compartilhada`: "Responsável técnico" vira "Responsável técnico +
  administrador funcional (negócio)";
- `fornecedor` e `isolada`: vira "Responsável de negócio", com o acréscimo
  ", com apoio do fornecedor" no caso de `fornecedor`.

Contagem esperada (só perguntas sem natureza):

- [ ] As gerais da ficha são as seis do registro, em qualquer profundidade (eram 9 e 22 no refinamento de campos).
- [ ] Toda profundidade, e a ficha sem profundidade, pede d1, o2 e s4, salvo dispensa; o3, i8 e i10 são opcionais.
- [ ] Ativo só em SaaS não pede tecnologias de base; módulo usa as do sistema principal.
- [ ] As 24 combinações de natureza × profundidade devolvem uma ficha válida.

**Opção só do SaaS** (refinamento de campos, PR 6): "Responsabilidade do fornecedor (SaaS)" só aparece, e só é aceita, quando onde roda inclui `saas`.

**Cartão de leitura** (PR 6): é a visão padrão de quem não pode editar a ficha. Mostra o que faz, situação, áreas e funções, responsáveis, torre e N2, onde roda, criticidade, como pedir acesso ou suporte, integrações (recebe de / envia para), tecnologias com a situação de suporte, e a plataforma-pai, os módulos e as extensões. Não mostra completude, "Faltando", divergências, botões de ajuste, histórico nem perguntas restritas.

**Acabamento da ficha** (ajustes pós-teste, PR D):

- Camada 1: uma linha por campo; quem responde vai ao lado, menor ("Responde: gestor da
  torre"), sem repetir o nome do campo.
- Proposta que veio do registro (criticidade derivada) tem uma etiqueta só: "Proposta a partir
  do registro — confirme ou corrija".
- "Ferramenta da automação" só aparece onde se aplica; fora disso, a linha some.
- "Produto digital" só aparece na classificação da solução desenvolvida.
- Glossário em linguagem comum, sem os códigos dos questionários (Q2, Q4…) nem etiquetas entre
  colchetes (0029).
- No registro, "Em qual ferramenta ou plataforma ele roda?" lista primeiro componentes técnicos
  e produtos de mercado; módulos, extensões e painéis ficam fora.

### 5.3 Completude [`completude`]

```
completude = ( Σ dos campos aplicáveis da §5.1 (com onde roda e os dados do modal)
               [ok = 1, proposta = 0,5, falta = 0]
             + nº de perguntas obrigatórias respondidas )
           / ( nº desses campos + nº de perguntas obrigatórias )
```

Ativo que não é `sistema` vale 1. **Respondida** significa valor não vazio e que não
é **"Não sei"** (refinamento de campos, PR 5, §6.3): "Não sei" vale 0 e continua nas
pendências com o texto "Não sei: <pergunta>" (FN-1; antes, "A confirmar: …"). O campo
marcado "Não sei" (§6.4) tem o estado `nao_sei`, pesa 0 e entra nas pendências como
"Não sei: <campo>"; a marca vence o vazio e a proposta. A torre em "Não sei" deixa o líder e
o N2 em "não se aplica": conta uma pendência só (D7). O tipo declarado não conta na
completude, com ou sem marca. Na triagem, "não sei" segue
contando como "não" (§4). Pergunta restrita ou retirada não entra na conta. As
obrigatórias são as do registro (§5.2), e a opcional não conta (decisão do dono do produto de 11/12/2026, PENDENCIAS P89).

A empresa terceira só se aplica quando a o2 é uma das opções do registro que não é "Equipe
interna da Aegea". As duas opções do catálogo que ficaram fora do modal ("Área de negócio +
TI" e "A própria área de negócio") não têm terceiro, e a empresa fica "não se aplica".

---

## 6. Reaproveitar o que já foi dito [`derivados`, `aplicaDerivados`, `reaproveita`]

Se a mesma informação for pedida em dois lugares, a chance de erro cresce. Por
isso o servidor reaproveita.

### 6.1 Derivados: respostas preenchidas a partir de outra resposta

| Pergunta | Valor | Quando | Origem |
|---|---|---|---|
| `s1` | "Não" | triagem 2 (dados pessoais) = não **e** origem `declarada` | `registro` |
| `o2` | "Fornecedor do produto" / "Área de negócio + TI" / "A própria área de negócio" | gestão `fornecedor` / `compartilhada` / `isolada` | `registro` |
| `c2` | "Time interno da Aegea" / "Fábrica de software contratada" | `quem` = `ti` / `fabrica` | `registro` — **retirada** no refinamento de campos: o derivado não grava nem apaga mais nela; o PR 3 deriva a `o2` de `quem` |
| `i11`, `i4`, `i5` | "Responsabilidade do fornecedor (SaaS)" | onde roda é **só** `saas` **e** não foi recusado | `onde_roda` |

**Refinamento de campos (README de 16/11/2026, PR 3) — derivados novos:**

| Pergunta | Valor | Quando | Origem |
|---|---|---|---|
| `d2` | marca "Não depende de serviços de infraestrutura da Aegea" | onde roda é só `saas` | `onde_roda` |
| `s2` | "Brasil" | roda em `azure`, `onprem` ou `unidades`, sem `saas` | `onde_roda` |
| `s3` | "Pela internet" | onde roda é só `saas` | `onde_roda` |
| `s3` | "Internet e rede interna" / "Rede interna ou VPN/ZTNA" | não é só SaaS e triagem 3 = sim / não (fora da carga) | `registro` |
| `i6` | "Responsabilidade do fornecedor (SaaS)" | onde roda é só `saas` | `onde_roda` |
| `o2` | "Fábrica de software contratada" / "Equipe interna da Aegea" | `quem` = `fabrica` / `quem` = `ti` e natureza `desenvolvida`; a gestão vem antes (P28) | `registro` |
| criticidade (Camada 1) | proposta "Alta" (`criticidade_origem = derivada`, conta meio) | triagem 1 = sim, fora da carga, e criticidade vazia; some se a triagem deixa de dizer sim; salvar o campo a confirma | `registro` |

A `c2` saiu da ficha (PR 2) e deixou de ser derivada. No registro, a pergunta 3 da
triagem vem "Sim" quando ele roda no SaaS; se continua "Sim", a origem é `derivada`.
Vale também para o onde roda **herdado** (ajustes pós-teste, A2): do sistema
principal, para quem roda dentro dele, ou da plataforma informada em "Ferramenta".
O texto de apoio diz de onde veio ("Marcada: roda na <plataforma>
(SaaS)", no formato de rótulo da revisão de 11/11). A triagem já gravada não é reescrita: quem respondeu "Não" continua
com a divergência da §8.1.

**Regras de gravação:**

- O derivado é gravado como resposta, com `origem = derivada` e
  `derivada_de` (`registro` ou `onde_roda`).
- Se a pessoa altera a resposta, a origem vira `declarada` e o derivado
  **nunca** a sobrescreve de novo.
- Se a fonte muda (por exemplo, a gestão foi reclassificada), o derivado que
  ainda está intacto (`valor == valor derivado`) é recalculado; o que a pessoa
  alterou fica.
- Triagem com origem `padrao` (carga) **não** gera derivado. É a correção do v54:
  antes, 154 ativos ganhavam `s1 = Não` sem ninguém ter respondido.
- Os derivados são reaplicados no registro, na conclusão da fila, na
  reclassificação e ao salvar a Camada 1.

### 6.1.1 Herança do sistema principal ou da plataforma (refinamento de campos, PR 3)

Módulo e extensão herdam do sistema principal (`pai_id`); dados, low-code (solução
desenvolvida com `quem = area`) e automação (robô, ajustes pós-teste B4) herdam da
plataforma ligada pela ferramenta. Sem plataforma informada, a pergunta é feita.

| Pergunta | Módulo | Extensão | Dados / low-code / automação |
|---|---|---|---|
| o2, o3, o4, o5, o8, o9, o10, i10 | herda se vazia | — | — |
| i4, i5, i11, i12, d2, s3 | herda se vazia | herda se vazia | — |
| s2, s4 | herda se vazia | herda se vazia | herda |

**Módulo e extensão: herda se vazia** (decisão do dono do produto, 24/11/2026). A
pergunta aparece no filho e pode ser respondida; a resposta própria vale. Em branco, a
ficha mostra a do pai (`herdada_de_id`, `herdada_de_nome`) e marca `herda_se_vazia`.
"Limpar" a própria volta a herdar. A obrigatoriedade segue a profundidade, e a pendência
só existe se nem o filho nem o pai responderam. O derivado não grava nessas perguntas
(esconderia a resposta do pai). A migration 0035 tirou as dispensas "módulo: herda da
plataforma-pai" (contrato e continuidade) e "extensão de plataforma" (continuidade).

**Dados, low-code e automação: herda.** É uma dispensa com o motivo "herda de <nome>": a
pergunta não é obrigatória, a ficha mostra o valor da plataforma só para leitura, e
responder no filho é 422.

Nos dois casos, **o valor é lido do pai na hora, nunca copiado**. Sem pai ou plataforma
conhecidos, nada é herdado.
Na ficha, a herdada aparece **aberta** na sua camada, fora do "responder mais" e do
contador, com "Herdado de <pai>" e o link; sem resposta no pai, "—" e "Herdado de <pai>
(ainda sem resposta)" (ajustes pós-teste, B2). Na Básica, as camadas 2 a 5 inteiras ficam
no "responder mais", e a herdada vai junto da sua camada.
Onde roda e tecnologias de base, que são da Camada 1, ficam para o PR 5 (P30).

### 6.2 Reaproveitamento na pergunta (o que muda na tela, sem gravar)

| Pergunta | O que muda |
|---|---|
| `s1` | triagem 2 = sim com origem diferente de `padrao` → tira a opção "Não" e acrescenta a dica "No registro você disse que ele guarda dados pessoais: falta só dizer o tipo." |
| `o2` | gestão `ti` → tira "A própria área de negócio" |
| `o4` | com `fornecedor` informado no registro → dica com o nome |
| `b1` | com áreas no registro → dica com as áreas |
| `i2` | com dependências de parada registradas → dica com o resumo [`resumoImpacto`] |
| derivada intacta | dica "Preenchida a partir de …. Corrija se não for o caso." |

- [ ] Nenhum ativo da carga ganha derivado de triagem com origem `padrao`.
- [ ] Mudar a resposta derivada a torna `declarada`; reaplicar os derivados não a altera.
- [ ] SaaS → `i11`, `i4`, `i5` preenchidas; mudar onde roda para Azure apaga os derivados intactos.

### 6.4 "Não sei" é resposta declarada (FN-1, D2)

"Não sei" é o que uma pessoa respondeu, não a falta de resposta. Nas perguntas do catálogo,
fica em `resposta.nao_sei`. Nos campos do registro que não são pergunta, fica em
`ativo.campos_nao_sei` (0053), com quem e quando na trilha. A lista fechada: `familia`,
`natureza_declarada`, `fornecedor`, `torre`, `lider_da_torre`, `n2`, `responsavel_tecnico`,
`bp`, `responsavel_negocio`, `criticidade`, `tolerancia`, `funcoes`, `empresa_terceira`,
`acesso_canal` e `onde_roda` (`dominio/nao_sei.py`). Nome, descrição, status, produto digital e
Owner não aceitam "Não sei" (D6): 422 com o campo. Código fora da lista ou repetido é 422, e o
banco também recusa. O campo nunca guarda o valor e a marca juntos: os dois no mesmo pedido
são 422; responder o campo depois tira a marca (`PATCH /paisagem`, `PUT /funcoes`,
`PUT /hospedagem`); marcar "Não sei" num campo com valor, na edição, tira o valor, que fica na
trilha (Q3, FN-2). Nenhum ativo de antes recebe marca. O código `confirmar` de onde roda e da
situação continua sendo "ninguém respondeu" e não vira "Não sei".

O "Não sei" da gestão vai em `modelo_gestao = "ns"`, como o da régua: manda o ativo à fila
(D16). Na triagem, "não sei" segue contando como "não" (§4, D15).

---

## 7. Dependências e impacto [`simular`, `rebuildDeps`]

### 7.1 A ligação

`dependencia(origem, destino, tipo, grau, fluxo, situacao, observacao, fonte)`:

| Tipo | Sentido | Quem declara |
|---|---|---|
| `dados` | origem envia para destino | `d1` |
| `infra` | **origem é o provedor**; se ela parar, o destino para | `d2` |
| `para` | se a origem parar, o destino `para` ou `degrada` (`grau`) | `d3` |

Mais:

- `fluxo` ∈ {`negocio`, `identidade`, `logs`, `arquivos`};
- `situacao` ∈ {`ativa`, `planejada`};
- os detalhes de `d4` (meio, frequência e quem mantém) ficam na ligação;
- **destino fora do inventário** é aceito como texto (`externo`), sem virar
  ativo.

**Gravar só os dados** (RF-2, 12/12/2026). O `PUT /dependencias` substitui o que a ficha declarou.
Com `substituir` = `tudo` (o padrão), entram as ligações dos três tipos, as funções afetadas e as marcas
"não troca dados", "não depende de infraestrutura" e "nada para junto". Com `substituir` = `dados`,
substitui só as ligações `dados` declaradas no ativo e a marca "não troca dados" (d1). As ligações
`infra` e `para`, as funções afetadas e as respostas d2 e d3 ficam como estão. Se o corpo trouxer
ligação `infra` ou `para`, ou os campos `funcoes_afetadas`, `sem_infra` ou `sem_impacto` (mesmo
vazios ou falsos), a resposta é 422. A regra fica em `dominio.dependencias.tipos_substituidos`. O editor da
ficha manda `dados` (RF-F2), porque ela deixou de perguntar a d2 e a d3 (P89); o registro único usa `tudo`.

### 7.2 Ligações que nascem de outra resposta

Estas ligações levam `fonte = resposta:<pergunta>` e são recalculadas quando a
resposta muda:

- `a3` (ferramenta da automação) = "Power Automate" → ligação `infra` de
  `microsoft-power-platform` para o robô, com observação `ferramenta`. Trocar a
  ferramenta para UiPath **desfaz** a ligação.
- `s4` (login) = "SSO pelo Microsoft Entra ID" → `infra` de
  `microsoft-entraid`; "Active Directory (LDAP / Kerberos)" → `active-directory`.
  Observação `login (Camada 5)`.

O mapa `resposta → ativo provedor` é tabela, não constante.

**Sistemas com mais conexões** (daily de 19/11/2026): a tela das Interdependências, sem sistema escolhido, mostra os 12 sistemas da base com mais dependências registradas. Conta as duas pontas de cada ligação, as confirmadas e as "a confirmar" (o cartão diz quantas são a confirmar), e a ligação de um ativo com ele mesmo conta uma vez. Segue o filtro de torre e de status da base: a ligação com quem está fora conta para quem está dentro. Sem nenhuma dependência registrada, o bloco não aparece.

**Ligações sem cadastro** (CA-420 a CA-422, pedido de 17/12/2026): a tela, só do superusuário, lista os sistemas fora do inventário citados nas ligações (`destino_externo`), para a TI ver as conexões que não conhece. Entram só as ligações declaradas por pessoas: a sugestão da varredura ("a confirmar") fica de fora. As grafias se agrupam pelo nome normalizado do §1 (sem acento, sem caixa, espaços colapsados), e a linha mostra a grafia citada por mais ativos (no empate, a primeira em ordem alfabética). Conta ativos distintos: o mesmo ativo citando o mesmo sistema várias vezes conta uma vez, e o sentido mostra os valores distintos (recebe, envia ou os dois). O nome que bate com um ativo do inventário, pela mesma regra que recusa o nome duplicado no registro, sai da lista sozinho. Ordem: mais citados primeiro e, no empate, pelo nome. A torre desativada não aparece no ativo (CA-415). O texto das fichas não muda.

**Juntar nomes** (CA-424 a CA-426): o superusuário diz que um nome é o mesmo sistema que outro, o principal. A junção só agrupa na tela: a linha do principal soma os ativos distintos dos dois e mostra os nomes juntados, e o texto das fichas não muda. Cada nome (normalizado) fica em no máximo um grupo vigente, e o grupo não faz cadeia: o nome já juntado ou já principal de um grupo recebe 409, e o principal precisa não estar juntado a outro (junta-se ao principal dele). Fica guardado quem decidiu e quando (`mesmo_sistema`, migration 0059). Separar não apaga: marca quem desfez e quando, e o nome pode voltar a um grupo. Só se juntam nomes que alguma ligação declarada cita e que não são de um ativo. Quando o principal passa a bater com um ativo do inventário, o grupo todo sai da lista; um nome juntado que bate sozinho, ou que nenhuma ligação cita mais, deixa de contar ativos, mas segue entre os juntados para a junção poder ser separada.

### 7.3 Simulação de parada

A entrada é um ativo. O cálculo:

1. Busca em largura pelas ligações `infra`, `para` e `dentro` que saem do ativo;
   anota o **nível** (1, 2, …) e o **caminho** (`via`).
2. `infra` e `dentro` sempre derrubam (`para`). `para` respeita o `grau`; só o
   que **para** propaga.
3. **Possivelmente afetados:** os destinos de ligações `dados` que saem de algo
   que parou e que ainda não estão no conjunto.
4. **Funções de negócio:** para cada função de negócio, se algum ativo dela caiu, ela
   **para** quando todos os ativos ativos dela pararam, e fica **parcial**
   quando só parte parou. As funções declaradas na seção `d3` da ficha ficam no banco,
   mas **não entram** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89).

**Só as ligações do registro e da varredura** (decisão do dono do produto de 11/12/2026, PENDENCIAS P89): a simulação e a cobertura
usam as ligações de dados (d1 e Integrações do registro), as que nascem de resposta do
registro (§7.2: ferramenta, componente, login) e as da varredura, confirmadas. As ligações
declaradas nas seções de infraestrutura e de impacto da ficha (fonte `ficha:d2` e `ficha:d3`)
ficam no banco e fora do Impacto, e a cobertura deixa de contar as respostas d2 e d3.
Confirmar uma sugestão de infraestrutura da varredura **mantém** a fonte `varredura:<origem>`
(a de dados vira `ficha:d1`). O que fica de fora e o caso das já confirmadas estão na P90.

**Só para leitura** (decisão do dono do produto, P136): a Propagação mostra também de quem o
ativo depende (`depende_de`) e as ligações fora do inventário (`externos`), as mesmas do mapa de
dependências da ficha, com as de fonte `ficha:d2` e `ficha:d3` e as "a confirmar". Os números não
mudam: sistemas que param, degradam, recebem dados, funções de negócio, críticos, menor tempo e a
cobertura saem só das ligações do Impacto, como acima.

**Quem roda dentro** (ajustes pós-teste, A1): todo ativo com `pai_id` igual ao
ativo simulado (módulo, extensão) **para junto**, nível 1, com o caminho "roda
dentro de <pai>". Vale em cadeia: o neto para quando o avô para. A ligação
`dentro` não tem linha em `dependencia`: sai do `pai_id`, não se edita na ficha
e não responde d1 a d4. A ficha do pai mostra o filho em "É dependência de" (e
em "Se parar, afeta"); a do filho mostra o pai em "Depende de". O filho
descontinuado não entra, e a "parte de" uma solução (`parte_de_id`) também não
(P47).

- [ ] Toda ligação `infra` do registro ou da varredura aparece na simulação; a declarada na seção d2 da ficha, não.
- [ ] Módulo e extensão param junto com o pai, inclusive em cadeia.
- [ ] A simulação roda para todos os ativos sem erro e sem laço infinito (grafo com ciclo).
- [ ] Infraestrutura da varredura confirmada continua no Impacto.

---

## 8. Divergências [`triPre`, `conflitos`, `abertas`]

São calculadas a cada leitura. Cada uma tem:

- `id`;
- `camada` (−1 triagem, 0 paisagem, 2 responsáveis);
- `titulo`;
- `descricao` em texto simples, com as `fontes` em campo próprio;
- `assinatura` (`sig`);
- `opcoes_de_correcao`.

### 8.1 Triagem × evidência (`tri0`…`tri3`)

Para cada pergunta da triagem, o servidor procura evidência forte na ficha:

| Pergunta | Evidência de "sim" | Evidência de "não" |
|---|---|---|
| 1 processo crítico | criticidade Crítica ou Alta; ou tolerância de até 4 h | criticidade Baixa |
| 2 dados pessoais | `s1` começa com "Sim" | `s1` = "Não" |
| 3 internet ou terceiro | `s3` contém "internet"; gestão `fornecedor` confirmada; onde roda = SaaS confirmado; `o2` indica terceiro | — |
| 4 cinco ou mais sistemas | 5+ ativos trocando dados com ele | — |

Desde a 0042, s1 e s3 não são mais perguntadas nem derivadas: num ativo novo, a evidência da
pergunta 2 não existe, e a da 3 vem só de gestão, onde roda confirmado e o2 (P91; revisto na
rodada 2).

Há divergência quando a evidência é forte e diz o contrário da resposta. "Não
sei" não diverge.

As opções de correção são: responder o outro valor na triagem; e, na pergunta 1
com base em criticidade, corrigir a criticidade.

### 8.2 Criticidade × tolerância (`crit-tol`)

| Faixa | Criticidade | Tolerância |
|---|---|---|
| 0 | Crítica, Alta | até 4 h |
| 1 | Média | até 24 h |
| 2 | Baixa | mais de 24 h |

As horas saem da tolerância [`hrs`]. Há divergência quando as faixas
diferem, **exceto** Média com tolerância acima de 24 h.

As tolerâncias são as do protótipo HTML (0043, Rodada AL): Até 15 minutos (0 h), Até 1 hora,
Até 4 horas, Até 1 dia (24 h), Até 3 dias (72 h), Até 1 semana e Mais de 1 semana (720 h). As
correções propostas usam Até 4 horas, Até 1 dia e Até 3 dias. A 0043 passou cada valor antigo
ao seu par e regravou a assinatura das divergências já resolvidas, para nenhuma reabrir.

### 8.3 Gestão × quem sustenta (`gest-o2`)

Só vale com a gestão confirmada.

| Gestão | Valores de `o2` que divergem |
|---|---|
| `ti` | "A própria área de negócio" |
| `fornecedor` | "Equipe interna da Aegea", "AMS (sustentação terceirizada)" |
| `isolada` | "AMS", "Fornecedor do produto", "Misto: interna + terceiros" |

As correções são: mudar `o2` para o valor sugerido da gestão, ou
**reclassificar** para a gestão que `o2` indica (§10).

### 8.4 Tolerância × Q2 da carga (`tol-q2`)

Quando a resposta "Tempo até virar problema" do questionário Q2 (vindo da
carga) cai em outra faixa que a tolerância registrada, há divergência. A regra
da planilha é que o Q2 prevalece, então a correção proposta é usá-lo.

### 8.5 Resolver

Uma divergência sai de "aberta" de três jeitos:

- aplicando uma correção;
- com justificativa de 10+ caracteres, que grava
  `divergencia_resolvida(assinatura, justificativa, por, quando)`;
- por uma correção que muda a triagem ou a gestão (`via = correcao`).

**A resolução vale para aquela assinatura.** Se os dados mudam e a divergência
volta com outra assinatura, ela reabre.

**Toda correção é um clique, sem perguntas**, como na criticidade × tolerância
(CA-447). A divergência aponta o conflito e cada opção diz o que muda:

- `triagem`: muda só a resposta apontada da triagem para o valor da evidência
  ("Mudar a resposta da pergunta 3 da triagem para Sim"); as outras três ficam;
- `gestao`: muda o modelo de gestão para o indicado ("Mudar o modelo para …");
- a natureza, o principal, a camada e a régua ficam; a profundidade segue a
  triagem; a correção da gestão não grava triagem;
- como toda mudança de classificação fora da fila (§10), o selo quebra e o
  histórico conta antes → depois, além de "Divergência corrigida".

`aguardando_reclassificacao` continua na resposta, sempre falso.

- [ ] Ficha com divergência aberta não pode ser aprovada.
- [ ] Justificativa com menos de 10 caracteres é recusada (422).

---

## 9. Fila de classificação [`naFila`]

A fila é dos ativos `tipo = sistema`, com situação diferente de
`desativado`, e **sem natureza ou sem gestão**.

O motivo da fila, e o aviso do registro, listam **todas** as respostas "Não
sei", na ordem da tela e só das perguntas que a tela mostrou: "Falta saber:
quem construiu, se roda dentro de outro sistema." Origem: README de
refinamento de campos (16/11/2026), B4.

Concluir a classificação de um ativo da fila:

- é de quem edita o ativo (Owner do ativo ou superusuário);
- pede só a natureza escolhida, mais o sistema principal quando ela roda dentro de
  outro sistema (módulo e extensão), e a gestão se o ativo ainda não tem uma (§10.1);
- a forma de antes (o assistente do registro, em modo "confirmar", com a régua e a
  triagem gravadas com origem `declarada`) continua aceita;
- reaplica os derivados;
- registra no histórico.

- [ ] Concluir tira o ativo da fila, e o número do Início cai junto (41 → 40 na carga atual).
- [ ] Ativo na fila não pode receber selo.

---

## 10. Reclassificação [`openReg('reclass')`]

**Quem reclassifica:** quem edita o ativo (Owner do ativo ou superusuário).
A reclassificação grava a natureza escolhida (§10.1) ou, pela forma de antes,
refaz o registro com as respostas novas e calcula natureza, gestão e
profundidade; ela **vale na hora**. Não há pedido nem aprovação. A
justificativa é opcional; escrita, vai para o histórico.

Ao reclassificar:

- a natureza, a gestão (confirmada) e a profundidade viram as calculadas (só pela
  natureza, a profundidade fica);
- pela régua, a triagem anterior vai para o histórico, e a nova é gravada com
  origem `declarada`;
- a camada de arquitetura é recalculada (§2.4);
- os derivados são reaplicados;
- `classificacao_origem = reclassificada`;
- **o selo quebra** com "Classificação alterada (reclassificação)";
- o histórico registra quem, quando e "natureza · gestão · profundidade antes →
  depois", e a trilha guarda cada campo com o valor anterior e o novo.

Ativo na fila não é reclassificado: conclui-se a classificação (§9). As travas
de ciclo (o ativo dentro dele mesmo) e de principal desativado continuam.

### 10.1 Reclassificar só a natureza (CA-446 a CA-448)

Reclassificar e concluir a classificação aceitam **só a natureza escolhida**,
sem a régua e sem as quatro perguntas da triagem. Nada que a pessoa não
respondeu é inventado:

- módulo e extensão pedem o sistema principal: o enviado, ou o que o ativo já
  tem (o ligado, como principal ou "parte de", ou o respondido na régua com
  "roda dentro de outro sistema"); as outras naturezas ficam sem principal;
- o subtipo da extensão é o que o ativo já tinha, ou o de quem fez a parte
  respondido na régua; sem nenhum dos dois, fica sem subtipo;
- o "parte de" fica só enquanto o ativo continua Solução desenvolvida;
- a gestão é a enviada ou a gravada (o componente técnico segue com a TI);
- a camada fica se a natureza e o principal não mudam; senão sai da natureza
  (§2.4);
- a régua, a triagem e a resposta de produto ficam como estavam; a
  profundidade também, salvo a elevação pela criticidade Alta ou Crítica
  (§6.2), que vale em toda gravação da classificação; o produto digital sai
  da natureza e da resposta gravada;
- o selo, o histórico, a fila e as permissões são os de sempre (§9 e §10).

A correção de divergência que muda a triagem ou a gestão (§8.5) também não
refaz a natureza pela régua: é um clique que muda só a resposta ou a gestão
indicada.

**Pedidos de antes:** os pedidos que esperavam a Arquitetura quando a
reclassificação passou a valer na hora foram **arquivados sem aplicar**
(situação `arquivado`, com data e motivo), e cada ativo ganhou um evento no
histórico. Nada foi apagado. Os aprovados e recusados ficam como estavam. O sistema não lê mais
pedido pendente: um que uma versão antiga ainda grave durante a implantação não
bloqueia o selo nem aparece na ficha, na base ou no Início.

- [ ] Reclassificar muda a natureza na hora e aparece no histórico com antes e depois.
- [ ] A ficha não tem rota que mude a natureza diretamente (`PATCH` com `natureza` → 422).

---

## 11. Catálogo de tecnologias [`compStatus`, `sysSuporte`, `setRadar`, `excValida`]

### 11.1 Cadastrar uma versão

| Regra | Mensagem |
|---|---|
| produto e versão obrigatórios | "Informe produto e versão." |
| fonte da data obrigatória | "Informe a fonte da data (página do fabricante ou contrato)." |
| quem cadastra | vem da sessão. O protótipo pede o nome |
| suporte estendido não pode terminar antes do padrão | "O suporte estendido não pode terminar antes do padrão." |
| produto + versão normalizados já existem | 409 "SQL Server 2019 (Microsoft) já está no catálogo." |
| produto igual ao nome de um ativo | aviso: "Já existe um ativo com esse nome: …. Este catálogo guarda só a versão do software." |
| tipo | `produto`, `banco`, `so`, `runtime`, `framework`, `ot` |
| versão com marcador de atualização (`CU`, `SP`, `KB` seguidos de número; `Update`, `Patch`, `build`) ou com mais de dois níveis numéricos (ajustes pós-teste, C3) | 422 "Cadastre só a versão principal: 2019, não 2019 CU22." |

- [ ] "  sql server " + " 2019 " é reconhecido como duplicado.
- [ ] Nenhuma tentativa inválida cria linha.

**Excluir** (ajustes pós-teste, C3): quem tem `cadastra_tecnologia` exclui a tecnologia
que **nenhum ativo usa**, com confirmação na tela. Excluir é `ativa = false`: ela some do
catálogo e da escolha na ficha, a linha fica e a exclusão vai para `tecnologia_evento`
("Excluída do catálogo", com quem e quando). Com ativo ligado → 409 "Desligue dos ativos
antes.". A ligação com ativo **descontinuado** também conta: a lista traz `pode_excluir`, e a
tela só oferece excluir quando ele é verdadeiro. Excluir trava a tecnologia com `FOR UPDATE`,
e quem liga trava com `FOR SHARE` e relê `ativa`: um espera o outro. Aceitar exceção só confere
`ativa`, sem travar a tecnologia, para a decisão de radar não esperar quem segura o ativo.
Exceção em tecnologia excluída → 409 "Esta tecnologia foi excluída do catálogo.". A versão
excluída continua ocupando a chave: cadastrá-la de novo é 409 de duplicado (P52).

### 11.2 Situação de suporte, calculada pela data de hoje

```
sem data padrão                     → desconhecida
padrão a mais de 365 dias           → suportado
padrão nos próximos 365 dias        → proximo
padrão vencido, estendido no futuro → estendido
padrão e estendido vencidos         → sem
```

**Situação do ativo** [`sysSuporte`]:

- `na` se só SaaS ou módulo;
- `sem-dado` se não tem tecnologia;
- senão, a pior situação entre as tecnologias **sem exceção válida**;
- `excecao` quando há exceção e a pior restante não é `sem` nem `estendido`.

A ordem de gravidade é: sem > estendido > proximo > desconhecida > suportado.

### 11.3 Radar

`adotar`, `manter`, `evitar`, `proibido`. É definido por `define_radar`, com
`radar_fonte` (texto: "Arquitetura, comitê de 10/11"). O cadastro recebe uma
**proposta de radar** calculada [`COMP_MATRIZ`/`COMP_CFG`, ver o protótipo]
com fonte "Proposta", que alguém confirma. A 0049 renomeou o valor antigo.

| Situação de suporte | Proposta |
|---|---|
| suportado (a versão mais nova do produto) | adotar |
| suportado (há versão mais nova) ou próximo do fim | manter |
| só estendido, perto ou longe do fim | **evitar** (nunca "Manter" sem o suporte padrão; ajustes pós-teste, C2) |
| sem suporte | proibido |
| sem data | nenhuma |

A 0027 trocou para "evitar" as propostas "manter" já gravadas de versão só em estendido;
decisão da Arquitetura não muda.

`proibido` bloqueia ligar a tecnologia a um ativo **novo** (registrado depois
da decisão) sem exceção. **Proposta não bloqueia nem diz que bloqueia**: na ficha, o aviso de
uma proposta é "<tecnologia> — Proposta: proibir. A Arquitetura ainda não decidiu;
nada é bloqueado."; só a decisão da Arquitetura mostra o que de fato acontece ("ativo
registrado depois da decisão não pode usá-la sem exceção").

### 11.4 Ligar tecnologia a ativo

A ligação tem origem: `pessoa`, `proposta` ou `exemplo` (só na carga
sintética). Ela não se aplica a ativo só em SaaS nem a módulo.

### 11.5 Exceção (risco aceito)

Grava ativo, tecnologia, `valida_ate`, justificativa (10+) e quem aceitou
(o owner do ativo ou o superusuário: a exceção é registro do ativo). Enquanto vale, a tecnologia sai da conta do risco do
ativo; vencida, **quebra o selo**.

- [ ] Mudar a data de fim de suporte de uma versão para o passado faz o selo dos ativos que a usam ir de aprovado para "verificação necessária".

---

## 12. Selo de qualidade [`seloInfo`, `seloBloqueio`, `aprovador`, `seloQuebra`]

### 12.1 Aprovar

Pode aprovar o **Owner do ativo** com o perfil Owner, dentro ou fora da TI, ou o
superusuário, como contingência (P106, P107). Os responsáveis técnico e de negócio não
aprovam. Quem não pode recebe 403 "Só o Owner deste ativo, ou um superusuário, aprova o
selo. Peça a um deles a conferência da ficha.". O papel gravado do aprovador é "Owner", ou
"plataforma" quando aprova um superusuário que não é o Owner. A aprovação é **recusada**
quando:

| Bloqueio | Mensagem |
|---|---|
| situação `desativado` | "Bloqueado: sistema descontinuado" |
| na fila | "Bloqueado: ativo na fila de classificação" |
| divergência aberta | "Bloqueado: divergências abertas" |
| campo aplicável em falta, pergunta obrigatória sem resposta ou em "Não sei" (refinamento de campos, PR 5, §6.4) | "Bloqueado: N pendências" (com N = 1: "Bloqueado: 1 pendência"; FN-2, D17) |

O bloqueio de campo em falta usa as mesmas pendências da completude (§5.3): os dados do
modal de registro entram nele (Rodada AL). O campo em "Não sei" (§6.4) conta como pendência,
igual ao campo em falta: o número de pendências do bloqueio é o mesmo (FN-1). Um ativo que já existe sem família, líder,
owner, BP, canal de acesso ou empresa terceira não é aprovado até ter esses dados. O
selo já aprovado não se quebra por isso: a quebra vem só de edição (§12.2). Mudar um dado do
modal que já tinha valor (família, líder, owner, BP, canal de acesso) quebra o selo. A marca
"não se aplica" do BP e do responsável de negócio conta como valor: desmarcá-la, ou trocá-la por
uma escolha (que a desmarca), quebra o selo; marcar o que estava vazio, não.

A aprovação grava `aprovado_por`, `aprovado_em` e `profundidade`. Ela **não**
apaga as quebras anteriores: só as posteriores a ela contam.

### 12.2 Estado, calculado na leitura

- **Nunca aprovado:** sem aprovação.
- **Aprovado:** última aprovação sem nenhum motivo abaixo.
- **Verificação necessária:** há um ou mais motivos:
  - quebras gravadas depois da aprovação (edição de campo da Camada 1 ou de
    resposta, reclassificação);
  - divergência aberta;
  - prazo vencido: `aprovado_em + 12 meses`, para todo ativo (decisão do dono do produto de 11/12/2026, PENDENCIAS P89); o prazo de 6
    meses da Profunda saiu, e `profundidade.meses_do_selo` fica só como dado;
  - exceção de tecnologia que venceu depois da aprovação;
  - tecnologia ligada que ficou **sem suporte** depois da aprovação, e sem
    exceção válida.

A leitura devolve `estado`, `motivos[]`, `vence_em`, `dias_para_vencer` e o
aprovador (nome e papel). O front destaca o selo a 30 dias do vencimento.

**A mudança de um valor que já existia** na Camada 1 e nas respostas, depois de uma
aprovação, grava uma quebra com o nome do campo ("Responsável técnico alterado"). A
quebra é **fato gravado**, não cálculo. **Preencher o que estava vazio não derruba o
selo** (refinamento de campos, PR 5, §6.4): campo sem valor, onde roda "Sem resposta" (código `confirmar`),
lista vazia de áreas ou funções e resposta vazia ou em "Não sei".

- [ ] Aprovar dá o selo; editar a ficha depois o derruba para "verificação necessária".
- [ ] Com divergência ou pedido pendente, aprovar devolve 409 com a mensagem da tabela.

---

## 13. A base e as leituras [`visible`, `passFilter`]

**A base** é o conjunto de ativos filtrado por:

- torre (`todas` ou uma);
- situação: `ativos` (padrão) = `em-uso`, `implementacao`, `substituicao`;
  `todos`; ou uma situação específica. Na tela (daily de 19/11/2026), o filtro tem só
  **Ativos** (`ativos`), **Inativos** (`desativado`) e **Todos** (`todos`); outro valor na URL
  cai em Ativos. O Início diz "Base: N sistemas ativos".

**A torre que a leitura mostra** (CA-407): toda tela que agrupa, filtra ou mostra a torre (Início,
Mapa de funções, Tech for Business, Tech for Tech, Avaliação, sistemas mais conectados, lista
de ativos e busca) lê a torre, o N2, o Responsável do N2 e o líder das tabelas de hoje, e a edição
aparece logo depois de salva. O ativo com N2 aparece na torre em que o N2 está hoje: mover o N2
leva os ativos dele. A **torre desativada** some de todas as telas, mesmo com ativos, e eles
contam em **"Sem torre"**; o recorte pela torre desativada fica vazio. O cadastro do ativo não
muda: a ficha mostra a torre gravada, e reativar a torre traz os ativos de volta. A torre dos
BPs segue a mesma regra (CA-415): desativada, some de toda tela e os ativos dela contam em
"Sem torre"; o ativo de outra torre com BP de negócio marcado fica na torre dele, e a marca no
cadastro não muda. Ativa, ela ainda some da árvore sem nenhum BP e sem ativo. O agrupado por torre segue a ordem da
Administração, e "Fichas a completar" separa por N2, mesmo com nomes iguais. A edição da
estrutura (torre, N2, líder e a pessoa que lidera) não espera o cache das telas, e cada tela
sai de uma fotografia em que ativos e estrutura são do mesmo instante: nenhum ativo some.
**Exceção:** a planilha de ativos (download e importação) é ferramenta de edição e espelha a
ficha: mostra a torre gravada no ativo, também a desativada e a de antes de mover o N2.

### 13.1 Início

**Pessoas não viram ranking** (README de refinamento de campos, PR 7): nas telas abertas a todos, pendência e risco aparecem por torre, N2 ou ativo, nunca por pessoa. "Fichas a completar" agrupa por torre e N2 (`grupo`); o nome aparece só como quem responde, sem número ao lado. **Minhas fichas** (`GET /api/inicio/minhas-fichas`) lista, para cada pessoa, só as fichas em que ela é responsável técnica ou de negócio. A Tech for Business não mostra completude nem "sem responsável" por líder ou N2, e as listas de sistemas só mostram a completude a quem edita fichas.

Os números, todos sobre a mesma base:

- sistemas em uso;
- na fila de classificação;
- sem responsável técnico;
- com divergência aberta;
- selo (aprovado, verificar, nunca);
- reclassificações pendentes: sempre zero desde que a reclassificação vale na hora (§10); o
  número continua na resposta para o front em produção. Quem não decide vê só os próprios
  pedidos antigos, também na API;
- tecnologias sem suporte em ativo crítico;
- completude média.

- [ ] Início = base filtrada = Tech for Business (152 na carga atual).
- [ ] Fila do Início = ativos na fila (41); sem responsável técnico = base (21).

### 13.2 Mapa de Capabilities

**Componentes técnicos à parte** (refinamento de campos, PR 8): ficam no bloco "Tecnologia (componentes de TI)" (`componentes` em `GET /api/capabilities`), fora da leitura de sobreposição e lacuna.

**Busca** (PR 8): acha também pela função de negócio (pela área que usa, até dezembro de 2026).

**Quem usa e para que serve** (melhoria "quem usa / para que serve"): no registro, a etapa Alcance separa as duas perguntas em dois blocos, QUEM USA (`Quais equipes trabalham dentro dele?`, as áreas de Organização, obrigatória menos para componente) e PARA QUE SERVE (`Que funções de negócio ele sustenta? (opcional)`). Na ficha, os campos se chamam `Quem usa (áreas)` e `Para que serve (funções de negócio)`; nos filtros e agrupamentos, `Área que usa`. Mensagens: `Marque ao menos uma equipe que trabalha nele.` (registro), `Escolha ao menos uma equipe que usa.` (ficha) e o motivo do selo `"Quem usa" alterado`. A tela Organização → Áreas não muda.

**Sem quem usa** (dezembro de 2026, substitui o parágrafo acima no que trata de áreas): "Quem usa (áreas)" deixa de ser exigido no registro, na conclusão, no pedido de reclassificação, na aprovação e na ficha. `areas` é opcional na entrada. Ausente, nula ou vazia, ela deixa os vínculos do ativo como estão: na conclusão, no pedido de reclassificação (que guarda as áreas de hoje para a aprovação reaplicar) e na edição da ficha. No registro, ausente ou vazia faz o ativo nascer sem áreas; ali `null` continua 422. Lista com áreas ainda troca os vínculos, para o front atual seguir funcionando até a etapa final. O campo `area` da Camada 1 vale "não se aplica" e a dica da b1 não cita mais áreas. Nenhum dado nem a tabela `ativo_area` se apagam.

**API sem áreas** (dezembro de 2026, etapa final do "Sem quem usa"; substitui o parágrafo acima, que descreve a etapa anterior): `areas`/`area` saem das entradas e saídas (registro, conclusão, reclassificação, ficha, base, busca), o agrupamento `agrupar=area` e as rotas `POST`/`PUT /api/organizacao/areas`; a organização não devolve mais `areas`. O campo `area` sai da Camada 1. Registro, conclusão e pedido de reclassificação ainda aceitam a chave `areas` de um cliente antigo e a ignoram: os vínculos do ativo ficam como estão. O `PATCH /api/ativos/{id}/paisagem` recusa a chave com 422 (`Campo desconhecido: areas.`), como qualquer campo desconhecido. O pedido de reclassificação grava `areas = []` na coluna antiga, e a aprovação não lê nem aplica áreas, nem as dos pedidos gravados antes. As tabelas `area` e `ativo_area` e os dados delas ficam.

**Funções de negócio obrigatórias** (dezembro de 2026): fora do componente, o registro (`POST /api/ativos`) e a ficha (`PUT /api/ativos/{id}/funcoes`) recusam a lista vazia com `Escolha ao menos uma função de negócio no Mapa de Capabilities.` (422). Natureza ainda não sabida também exige. Na Camada 1, `funcoes` sai de opcional para "Faltando" e conta na completude (§5.1); como o selo só aprova com a Camada 1 completa (§6.4), um selo novo não se aprova enquanto faltar função. O selo já aprovado não cai por isso: ele segue até a próxima quebra (§6.4). Concluir a classificação, pedir reclassificação, aprová-la e editar outros campos da ficha não exigem funções: o ativo antigo sem nenhuma segue esses caminhos.

**Função de negócio** (melhoria das funções de negócio): o conceito tem um nome só em toda a tela, `Funções de negócio`; onde a pessoa escolhe ou vê as funções de um ativo, o rótulo é `Funções de negócio (Mapa de Capabilities)`. A escolha, no registro e na ficha, é num modal com o próprio Mapa de Capabilities (no celular, uma lista por bloco). O modal usa `GET /api/capabilities`, que traz todas as funções em qualquer filtro (o filtro só muda as contagens) e pede só `le`. Salvar na ficha segue a edição da paisagem com `versao`: marca `funcoes_confirmadas`, registra `Funções de negócio alteradas` e quebra o selo. Tabela, coluna, rota e campo continuam `funcao`, `funcoes` e `/api/capabilities`.

**Mapa de funções editável** (dezembro de 2026, CA-410 a CA-414; revoga a D-12/F31, que só ampliava o catálogo por migration): quem tem `administra_dicionarios` edita o mapa na aba "Mapa de funções" da Organização (`/api/funcoes/*`, API.md). A **divisão** é o bloco e a **subdivisão** é a função de negócio; o grupo segue como texto opcional da subdivisão.
- O nome não se repete, sem diferenciar caixa, acento e espaços: a divisão entre as divisões; a subdivisão entre todas as subdivisões do mapa, de qualquer divisão, porque a planilha acha a função pelo nome no mapa todo. Repetido é 409 ("Já existe uma subdivisão com este nome no Mapa de funções…"); edição sobre versão antiga é 409. A carga já traz um nome repetido, "Controle de execução" em Operação (P075) e em Serviço de campo (P082): ele fica, as duas seguem editáveis sem trocar o nome, ninguém mais o recebe, e a planilha recusa esse nome como ambíguo ("aparece mais de uma vez na lista. Escolha pela ficha") (P143).
- Renomear não muda o id: as ligações dos ativos ficam, e a planilha passa a aceitar só o nome novo (o velho é recusado com "… não está na lista. Escolha um valor da aba Listas."). Renomear ou mudar de divisão dá versão nova a cada ativo ligado: a linha da planilha baixada antes é recusada como desatualizada, para que um nome antigo não ache outra função (depois de renomear P075, "Controle de execução" só acharia P082). O histórico de cada ativo ligado ganha o evento `funcao_renomeada` (ou `funcao_movida`, quando só a divisão muda), com quem fez. A planilha sai de um só instante do banco, e a importação trava os ativos pela ordem do id, a mesma da reorganização.
- O id de caixa excluída nunca volta: um pedido antigo com ele recebe 404 ou 422 e não cai numa caixa nova.
- A subdivisão muda de divisão levando os ativos e entra no fim da outra. A divisão nova entra no fim do mapa e, no mapa visual, em largura cheia.
- A divisão só se exclui sem subdivisões; a subdivisão, sem nenhum ativo ligado por "Para que serve" ou pelo impacto, desativado inclusive. A recusa diz quantos.
- Para excluir a subdivisão com ativos, cada ativo é transferido, um a um, para a subdivisão escolhida, nas duas ligações: quem já tem o destino só perde a origem, e o grau do impacto fica. O ativo ganha versão nova, a trilha grava a troca e o histórico, a frase "Função de negócio “A” passou para “B”, na reorganização do Mapa de funções por …". `funcoes_confirmadas` e o selo não mudam: é reorganização do mapa, não resposta nova do ativo. A transferência em lote fica pendente (P142).

**Responsável é uma pessoa com e-mail** (PR 8): responsável técnico e de negócio só se gravam com uma pessoa que tenha e-mail (do diretório ou do cadastro); nome sem e-mail é 422. A carga continua podendo gravar nome sem e-mail. Na tela, o campo
não promete aceitar o nome digitado: sem correspondência, diz "Ninguém com esse nome no
diretório nem no cadastro. Escolha uma pessoa com e-mail; empresa ou equipe vai em Quem dá
suporte."; com a busca fora, "Não foi possível buscar no diretório agora. Tente de novo em
instantes.". A recusa do Salvar aparece no campo trocado, com `aria-invalid` e o foco nele
(ajustes pós-teste, B6).

**Descontinuar** (PR 8): o pedido aceita `motivo` e `substituido_por` (outro ativo em uso), que vão para o evento do histórico. Não há reativação (P23, P44).

Para cada função e bloco do mapa: quantos ativos ativos, e quais. Funções com 0,
1 ou 2+ sistemas. Com uma simulação ativa, colore o que **para** e o que fica
**parcial**.

### 13.3 Tech for Business

Os ativos agrupados por torre → N2 → owner, ou pela área que usa, com o
responsável e a situação. Não tem filtro próprio além da base: o filtro de
torre escolhido no Mapa **não** fica escondido aqui.

### 13.4 Tech for Tech

Três visões:

- **Onde roda:** por hospedagem (`saas`, `azure`, `onprem`, `ot`, `confirmar`),
  com o confirmado separado do proposto.
- **Risco tecnológico:** tecnologia × situação de suporte × radar, com os
  ativos de cada célula e a criticidade deles. Mostra as exceções.
- **Plataformas e módulos** [`plataformasHtml`, `platRiscos`]: para cada
  ativo que é pai de algo, os grupos:
  - módulos;
  - extensões de terceiro;
  - customizações da Aegea;
  - partes;
  - automações que usam a plataforma como ferramenta.

  Cada item traz os riscos: extensão não testada a cada atualização ("Não" ou
  "Às vezes" em `e2`); ninguém corrige se a atualização quebrar (`e1`);
  módulo licenciado e sem uso (`m2`); sem responsável técnico.

### 13.5 Avaliação [`cobertura`]

Quatro grupos do IT Score for I&O. Cada linha é um indicador:

- `rotulo`;
- `nivel`;
- `base` (quantos entram);
- `ok` (quantos cumprem);
- `falta[]`, com os ativos;
- `nota`.

As linhas e as condições estão em `cobertura()` no protótipo e devem ser
portadas uma a uma. Exemplos:

- "Responsável técnico e N2 definidos";
- "Código na CMDB informado" (sem `isolada`);
- "Dependências registradas" (`d1` e `d2` respondidas);
- "Sistemas críticos com suporte do fabricante";
- "Fichas com selo aprovado";
- "RPO definido".

### 13.6 Busca

Busca por nome, descrição, responsável e tecnologia (`pg_trgm`). Devolve até 8
sugestões rápidas e uma lista completa. A busca sem resultado devolve lista
vazia, não erro.

### 13.7 Glossário

Os termos da tela vêm do servidor (`vocabularios.json → GLOSSARIO`), para não
existirem dois textos.

---

## 14. Histórico da ficha

Toda mudança de ativo, resposta, triagem, ligação de tecnologia e dependência é
registrada **por gatilho** (`ativo_auditoria`: campo, antes, depois, usuário,
conta do banco). Os fatos de domínio entram em `ativo_evento`, em frase de
gente:

- "Selo aprovado por …";
- "Reclassificação feita por …: … → …" (e, nos pedidos de antes, "Pedido de reclassificação
  arquivado sem aplicar…");
- "Divergência resolvida com justificativa".

A tela da ficha mostra os dois, do mais novo para o mais antigo. Na mudança de um campo que guarda id (torre, N2, BP, líder da torre, Owner e responsáveis), o histórico traz também o nome de antes e o de depois, e a tela mostra "<Campo>: <antes> → <depois>" (CA-288).

## 15. Varreduras na plataforma

As varreduras (Databricks, Azure, Entra ID, Illumio) trazem informação sobre os ativos. Ela
entra como apoio, nunca como resposta de gente.

### 15.1 Identificadores técnicos (V1)

Os nomes pelos quais o ativo aparece nas ferramentas, para a próxima varredura casar pelo
identificador e não pelo nome. Opcional: não entra em completude, pendência, divergência,
selo nem Avaliação, e não muda a `versao` do ativo.

| Tipo | Rótulo | Formato | Exemplo |
|---|---|---|---|
| `azure_grupo_de_recursos` | Azure · grupo de recursos | `^[-\w._()]{1,90}$` | `rg-analytics-bi-prd` |
| `azure_tag_aplicacao` | Azure · valor da tag de aplicação | 1 a 256 caracteres | `SCAE` |
| `entra_app_id` | Entra ID · ID do aplicativo (appId) | GUID | `7f257308-e006-4eaf-8fc6-f40b40cfb18c` |
| `databricks_catalogo` | Databricks · catálogo | `^[a-z0-9_]{1,255}$` | `aegea_projuris` |
| `databricks_schema` | Databricks · catálogo.schema | `^[a-z0-9_]+\.[a-z0-9_]+$` | `comercial.bronze_scae` |
| `illumio_rotulo_app` | Illumio · rótulo de aplicação | 1 a 255 caracteres | `AEAGEA-PRD-DBW-BI` |
| `outro` | Outro | 1 a 300 caracteres, com observação | — |

- **Quem:** os de um ativo, quem edita aquele ativo (Owner do ativo ou superusuário); o mapa de
  todos, só o superusuário. Quem não edita não vê nem sabe que existe: a ficha não traz a
  chave `identificadores`.
- **Formato:** o valor, sem espaços nas pontas, tem de bater com o `formato` do tipo; senão,
  422 "Use o formato de <rótulo>, como <exemplo>." (P53). O tipo `outro` exige observação.
  Tipo novo entra por migration, no dicionário `tipo_de_identificador`.
- **Comparação:** sobre o valor normalizado (sem espaços nas pontas e em minúsculas).
  Repetido no mesmo ativo → 409 "Este identificador já está no ativo.". Já ligado a outro
  ativo (grupo de recursos compartilhado) grava, e a resposta traz o aviso com os outros.
- **Histórico:** adicionar e remover entram em `ativo_evento` **sem o valor**:
  "Identificador técnico adicionado (Entra ID)". A tabela não tem gatilho de auditoria, que
  gravaria o valor num histórico que quem só lê também vê.
- **Correção:** não há edição; remove-se e adiciona-se de novo.
- **Envio único:** confirmar uma **sugestão** de identificador (§15.2) faz entrar na hora os
  dados da varredura guardados para ela, por até 30 dias depois da importação. Gravar o mesmo
  identificador à mão não os puxa, mas conta como confirmado: a ligação guardada com essa
  ponta entra quando a outra ponta for confirmada (P181).

### 15.2 Sugestão da varredura (V2)

O que a varredura encontra é **sugestão a confirmar**. Aparece na ficha com a fonte e a data
("Da varredura · Entra ID · 10/11/2026"), mas não conta como resposta, não gera derivado nem
ligação e não entra nos indicadores. Só uma pessoa com edição no ativo a transforma em
informação. As fontes aceitas são `entra`, `azure`, `databricks` e `illumio`; fonte nova entra
por migration.

| Alvo | Como fica a sugestão |
|---|---|
| Resposta (Camadas 2–5) | `resposta.origem = varredura`, com `varredura_fonte`, `varredura_em` e a evidência curta |
| Onde roda | grava em `ativo_hospedagem`, não confirmada, com `ativo.hospedagem_varredura_fonte` e a data |
| Tecnologia de base | `ativo_tecnologia.origem = varredura`, com a fonte e a data |
| Dependência | `fonte = varredura:<fonte>` e `a_confirmar = true` |

**Regras** (`dominio/varredura.py`, usado pelo importador do V4 e pelas ações da ficha):

1. **Não sobrescreve gente.** Resposta `declarada`, `derivada` ou `carga`, hospedagem
   confirmada, tecnologia `pessoa` e dependência de ficha ficam como estão. Valor igual (sem
   diferença de caixa e espaços) é `igual`. Valor diferente **não grava na ficha**: abre a
   divergência `varredura` ("A varredura da Azure de 10/11/2026 indica Exterior; a ficha diz
   Brasil."), com a correção "Usar o valor da varredura" (grava `declarada`, como se a pessoa
   tivesse respondido) e a resolução com justificativa, que é "Manter a ficha" (§8.5). A
   assinatura leva alvo, fonte e valor: resolvida, não reabre com a mesma sugestão; outro valor
   reabre. Tecnologia e dependência a mais não contradizem a ficha: só acrescentam.
2. **Varredura sobre varredura:** a coleta mais nova substitui a anterior no mesmo alvo; a
   mais antiga, ou da mesma data, não muda nada (fonte diferente: P66). Gravar ou trocar uma
   sugestão muda a `versao` do ativo: a confirmação de uma ficha lida antes dá 409.
   `Não sei` é resposta de uma pessoa: a sugestão diferente abre a divergência. O valor passa
   pelas opções que o PUT de respostas aceita naquela ficha (as que a triagem não descartou).
3. **Descartada não volta:** a sugestão que bate com `sugestao_descartada` (mesmo alvo e valor
   normalizado) é ignorada (`ja_descartada`).
4. **Completude:** resposta `varredura` não conta como respondida e, se obrigatória, aparece em
   "Faltando" como "Confirmar o que veio da varredura: <pergunta>". Onde roda e tecnologias da
   varredura valem `proposta` (0,5).
5. **Derivados e ligações (§6 e §7.2):** resposta `varredura` não gera derivado nem ligação, nem
   quando o provedor é registrado depois. Onde roda sugerido vale, para os derivados, como "a
   confirmar". Confirmada, gera os dois.
6. **Dependência `a_confirmar`:** aparece na ficha e no grafo, tracejada, com o selo "a
   confirmar". Não responde d1 a d4, não conta em "Dependências registradas", nas marcas
   `sem_*`, nos parceiros de dados nem na cobertura. Na simulação de parada nunca derruba:
   entra em `possiveis`. O `PUT /dependencias` não a toca. Se a resposta confirmada (a `s4`)
   aponta a mesma ligação, a sugestão vira a ligação da resposta.
7. **Selo:** gravar a sugestão não quebra o selo. Confirmar com o mesmo valor também não.
   Corrigir com outro valor quebra, como qualquer resposta.
8. **Indicadores** (Avaliação, Início, suporte do ativo) só leem o confirmado.
9. **Pergunta `retirada`:** a varredura não grava, e a sugestão pendente não se confirma.
   **`restrita`:** grava, e só `restrita_a` vê, conta, confirma ou descarta; a contagem da base,
   que é a mesma para todos, não a inclui. O valor sugerido passa pelas mesmas opções da pergunta
   (P59).

**Ações na ficha** (quem tem edição no ativo, com a `versao` do ativo; desatualizada → 409):

- **Confirmar:** resposta vira `declarada` com o mesmo valor; hospedagem fica confirmada;
  tecnologia vira `pessoa`; dependência sai de `a_confirmar`, com `fonte = ficha:d1` (d2, d3
  conforme o tipo) e `declarada_no_ativo` = este ativo. Gera derivados e ligações. Histórico:
  "Confirmado (varredura Entra ID de 10/11/2026)". A dependência confirmada guarda de onde veio
  (P185): a fonte, a data da coleta e a evidência (contagens, porta, datas; nada pessoal), e a
  ficha mostra "Veio da varredura · Illumio · 443/TCP; 309 fluxos · visto em 09/12/2026". A de
  dados (`ficha:d1`; é a que o Illumio, o Databricks e a Azure sugerem) se edita e se apaga como
  as outras da ficha (decisão do PO, 22/12/2026); editar não apaga de onde veio. A de infra e a
  de "para junto" (só o importador de CSV as sugere) guardam `varredura:<fonte>` e seguem sem
  edição na ficha (P90, P186). A coleta nova da mesma ligação já confirmada não muda nada (`igual`).
- **Corrigir:** é a edição normal; o valor novo grava `declarada`.
- **Descartar:** tira a sugestão e grava `sugestao_descartada` (P55); o descarte da dependência
  vale venha de qual ponta vier. Tirar a tecnologia sugerida pelo editor de tecnologias também
  é descartar. Histórico: "Sugestão da varredura descartada".
- **Confirmar todas:** todas as sugestões pendentes do ativo numa operação, menos as de
  identificador (abaixo), que se decidem uma a uma.

**Sugestão de identificador técnico (varreduras brutas, 1B).** A linha da varredura casa com o
ativo pelo **identificador técnico igual** (tipo e valor normalizado; §15.1), na hora. O
identificador que aponta para mais de um ativo não casa, nem a linha cujos identificadores
levam a ativos diferentes: a linha conta como "compartilhada". Sem identificador, o **nome de
sistema** da linha (aplicativo do Entra, catálogo ou schema do Databricks, tag ou grupo da
Azure, aplicação do Illumio; nunca nome de pessoa, e nome com `@` é recusado) é comparado com o
nome dos ativos pelo índice de trigramas (`%`, limiar padrão 0,3), fora os desativados:

- o ativo **mais parecido** recebe só uma **sugestão de identificador** ("A varredura do Entra
  ID achou o aplicativo “X”, parecido com este ativo. É ele?"); empate no primeiro lugar, ou
  nenhum parecido, é só contagem no relatório;
- **nenhum dado da linha entra** no ativo antes da confirmação: confirmada, ela vira
  identificador técnico, e os dados daquela linha **entram na hora**, guardados desde a
  importação (envio único, abaixo; decisão do dono, 21/12/2026, no lugar da Q3 de 20/12/2026);
- a sugestão é gravada ao aplicar a importação, nunca na simulação, e a linha é casada de novo
  na aplicação (o ativo desativado, ou o identificador que foi para outro ativo, não sugere:
  conta como obsoleta); uma por (ativo, tipo, valor), a coleta mais nova atualiza a data e
  troca o id, e quem decidia olhando a anterior recebe 422 "Atualize a ficha"; o que já é
  identificador do ativo não vira sugestão; a sugestão que já é identificador de outro ativo
  casa por ele;
- **quem vê e decide:** quem edita o ativo (Owner do ativo ou superusuário), como os
  identificadores (§15.1). Para os outros a ficha não traz a chave `sugestoes_de_identificador`;
- **confirmar** grava o identificador (autor = quem confirmou) e o evento "Identificador
  técnico adicionado (Entra ID)", sem o valor; **descartar** grava `sugestao_descartada` (alvo
  `identificador`, valor `tipo:valor normalizado`) e "Sugestão da varredura descartada": não
  volta a este ativo. Os dois mudam a `versao` do ativo. A tabela da sugestão não tem gatilho
  de auditoria, pela mesma razão de §15.1.

**Sugestão pela ligação entre as fontes (casamento prévio).** Um identificador **já
confirmado** no ativo gera, na mesma aplicação da importação, a sugestão dos outros
identificadores que as fontes ligam a ele por **chave exata** (`dominio/grafo_da_coleta.py`):

- **as ligações:** o recurso da Azure (`az_recursos_todos`) liga ao seu grupo de recursos e à
  sua tag de aplicação; a identidade gerenciada (`entra_service_principals` com `tipo`
  `ManagedIdentity`) liga ao recurso de nome igual; o aplicativo (GUID) liga aos schemas que
  usa no `dbx_uso_tabelas_90d` e aos da linhagem quando é o `ultimoUsuario`, e aos jobs e
  pipelines que executa (`executaComo`); o pipeline liga aos schemas da linhagem; o job liga à
  tag de aplicação das `tags` dele (as mesmas chaves da Azure). O job da linhagem não liga: o
  `entityId` não é o `jobId`;
- **até dois saltos** a partir do identificador confirmado; o que já é identificador de algum
  ativo não é sugerido nem atravessado;
- **não propaga:** a chave que liga **mais de 5 schemas ou mais de 5 ativos**; o identificador
  de mais de um ativo; o nome de recurso com mais de um grupo, tag ou aplicativo (nome repetido,
  identidade gerenciada repetida, ou com o nome de outro aplicativo do Entra ID) ou cujos
  vizinhos são de ativos diferentes; o schema no meio do caminho (dois aplicativos que leem o
  mesmo schema não se ligam). Cada identificador confirmado caminha sozinho, e o que alcança
  **mais de 5 de um tipo** (contando os que já têm dono: o grupo ou a tag de muitos recursos, o
  aplicativo de muitos schemas pelos pipelines) não sugere nenhum desse tipo. O schema de um
  catálogo que é identificador de outro ativo não é sugerido (casaria com os dois);
- a sugestão tem o motivo `ligacao_entre_fontes`, sem semelhança, e a pergunta diz o caminho
  até o que já é do ativo ("A varredura do Entra ID achou o aplicativo “X”, identidade
  gerenciada do recurso “X” da Azure, que já é deste ativo. É ele?"), só com nomes de sistema.
  Confirmar, descartar, quem vê, uma por (ativo, tipo, valor) e "descartada não volta" são os
  do nome parecido; a ligação vem antes do nome parecido na ficha e, na mesma data de coleta,
  toma o lugar da sugestão por nome parecido do mesmo valor. O aplicativo aparece pelo nome que
  o `entra_service_principals` da mesma importação dá ao `appId` (sem ele, pelo GUID). Nada entra no ativo antes da
  confirmação: os dados entram ao confirmar, como no nome parecido (envio único, abaixo);
- **o grafo é montado ao aplicar**, com os identificadores confirmados naquele momento, e por
  isso a ordem dos arquivos não importa. Os elos ficam na área do resultado da importação **sem
  ativo** (só nomes de sistema e GUIDs de aplicativo; e-mail, IP e pessoa nunca) e somem com
  ela, ao aplicar, ao falhar ou em 24 h.

**Envio único: os dados da sugestão ficam guardados até a decisão** (decisão do dono,
21/12/2026; `dado_da_sugestao`, 0066). A coleta sobe uma vez só:

- **o que se guarda:** na simulação, o achado cuja ponta não casou por identificador, mas pode
  virar sugestão de identificador (casou por nome parecido, ou tem identificador que o grafo da
  coleta liga: tag, grupo de recursos, aplicativo, schema), desde que cada ponta tenha casado
  ou esteja nessa espera. A ponta compartilhada e a sem nenhum identificador continuam só como
  número no relatório. Só os grupos que entram no ativo: ligações a
  confirmar, login, uso e detalhes do Databricks com leitura e escrita. **Os recursos da Azure
  (detalhes e onde roda) não se guardam nem entram pela confirmação** (decisão do dono). O
  recurso da Azure e o aplicativo do Entra ID que só casam por sugestão ficam, na simulação,
  como **índice** (o nome e os identificadores que esperam a sugestão; decisão do dono,
  22/12/2026, P178, 0068): a ligação e o uso da Azure e o login do Entra ID que os citam pelo
  nome ficam guardados com esses identificadores, e o relatório continua a contá-los "sem
  correspondência". O nome que a importação já casou vence o mesmo nome que só casa por
  sugestão; o mesmo recurso em dois arquivos é um só (identificador em comum), e recursos pendentes distintos com o mesmo nome não escolhem um (compartilhado), como o nome de dois ativos. O índice conta
  no mesmo teto, mas a poda não o tira: sem o do recurso sem sugestão, um nome de recursos distintos pareceria de um só; nunca é dado do ativo e sai ao aplicar, porque as linhas
  guardadas já levam os identificadores. Os
  dados são os da área do resultado: contagens e marcas, nunca e-mail, IP, host ou pessoa; o
  arquivo nunca fica;
- **ao aplicar** a importação, fica só o que tem sugestão de identificador pendente (de
  qualquer ativo), por **30 dias**; o resto apaga com a área. O achado cuja chave virou
  identificador confirmado **entre a simulação e a aplicação** (a sugestão antiga confirmada,
  ou o identificador gravado à mão) **entra na hora**, pelo mesmo caminho da confirmação
  abaixo (casa de novo, mesmos aplicadores, mesmas regras), e o resumo da aplicação conta em
  "dados guardados" quantos entraram e quantos não (mais de um ativo, ativo desativado ou erro
  ao gravar); cada ativo que recebeu ganha no histórico "Dados guardados da varredura levados
  ao ativo ao aplicar a importação", com a fonte e as contagens por grupo das linhas levadas ao
  aplicador. Só o da importação aplicada: o guardado de outra importação continua esperando a
  confirmação (P181). Junto ficam as **linhas-base**:
  o que cada ativo recebeu da mesma importação nos detalhes, login e uso em que algo ficou
  guardado, para a confirmação refazer a coleta inteira de qualquer ativo que receber (o
  sugerido, o da outra ponta, ou um sugerido depois; P182). A coleta mais nova da mesma fonte
  substitui o que estava guardado à espera da mesma sugestão (a chave em comum precisa estar
  sugerida). Até 200 mil linhas guardadas por importação. Ao chegar no teto, a simulação
  apaga da guarda o achado que não pode virar sugestão com o que já leu (o nome parecido e o
  que o grafo da coleta alcança, até dois saltos, a partir dos identificadores confirmados
  naquele momento; P180), e o teto passa a contar só o resto. Fica também o achado cuja chave
  já tem sugestão pendente ou já é identificador confirmado (confirmado durante o envio: entra
  ao aplicar, abaixo). Se ainda assim não couber, o
  achado não fica guardado, a importação segue e o relatório conta "dados de sugestão além
  do limite" (assunção A2). O achado de uma chave já guardada soma nela e não gasta o teto;
- **confirmar** a sugestão casa de novo as linhas guardadas daquela chave, como a próxima
  importação casaria, e elas **entram na hora** pelas mesmas regras da aplicação: cada
  importação vai inteira ao aplicador (todas as datas de coleta dela), a coleta mais velha que
  a gravada não muda nada, a ligação entra **a confirmar**, a descartada não volta, nada vira
  `declarada`. A segunda confirmação no mesmo ativo não apaga a primeira nem o que o ativo já
  tinha. A linha que casa com mais de um ativo, ou cuja ponta já casada é de ativo
  desativado, sai sem entrar; a que cai num ativo desativado pela chave sugerida fica, se a
  chave ainda estiver sugerida a outro ativo. A ligação cujas duas pontas esperam sugestão
  entra quando a segunda for confirmada, mesmo que as duas sejam confirmadas ao mesmo tempo, e
  a ponta gravada à mão conta como confirmada (P181). A mesma chave sugerida a dois ativos fica
  com quem confirmar primeiro (assunção A3). O histórico ganha "N dados guardados da varredura
  entraram com o identificador confirmado", com a fonte e as contagens por grupo ("Databricks:
  2 detalhes, 1 ligação"; sem nome de tabela, host ou pessoa; o outro ativo que recebeu por
  essa confirmação ganha o seu evento), e, se houver, "M não entraram" (mais de um ativo,
  ativo desativado ou erro ao gravar); o ativo que deu erro ao gravar tenta de novo na próxima
  confirmação nele. O
  uso da Azure que entra assim não desconta as chamadas entre recursos do mesmo ativo
  (assunção A1: muda só o número, não o "sim");
- **descartar** a sugestão apaga os dados guardados dela, a não ser que a mesma chave esteja
  sugerida a outro ativo. A limpeza periódica apaga o que passou dos 30 dias, e a simulação
  que falha ou vence (24 h) não deixa nada guardado;
- a ficha diz, em cada sugestão de identificador, quantos dados estão guardados
  (`dados_guardados`).

### 15.3 Uso medido (V3)

Três campos de apoio, com a data (`medido_em`) e a origem (`declarada` ou `varredura`, com a
fonte): "Está sem uso há mais de 90 dias?" (Sim/Não, em todas as profundidades), "Pessoas que
usam" e "Acessos nos últimos 30 dias" (opcionais). A data e a origem aparecem como legenda
("Medido em 04/11/2026 · Databricks"). **Não entram** em completude nem em pendência.

- **Coerência:** com acessos no mês, não está sem uso há 90 dias → 422 "Ele teve acessos nos
  últimos 30 dias, então não está sem uso há 90 dias."
- **Data:** não pode ser futura; pela ficha, o padrão é hoje.
- **A mais recente vale:** a pessoa sempre grava a sua (com a data dela); a varredura só
  substitui medição mais velha que a sua coleta. O uso não passa pelo "confirmar" do V2.
- **Medição antiga:** com mais de 180 dias, a ficha mostra "medição antiga". Só isso.
- **Divergência `uso-situacao`**, só com medição de até 120 dias:
  - em produção e sem uso há 90 dias: "A medição de 04/11/2026 indica que ele está sem uso há
    mais de 90 dias, mas a situação é Em uso." Corrige para "Em transição / descontinuação"; descontinuar
    é pela desativação (P61). Ou mantém com justificativa.
  - descontinuado com acessos: "Ele está como Desativado, mas teve N acessos nos últimos 30
    dias." Só se mantém com justificativa: o descontinuado não volta (P23, P62).
- **Histórico:** a medição anterior entra na trilha (`ativo_auditoria`), com antes e depois.
- Gravar o uso não muda a `versao` do ativo nem o selo (P60). A `o5` (licenças) continua como
  está; o número medido aparece ao lado dela só como referência.

**Uso por fonte e "usado nos últimos 90 dias" (varreduras brutas, 1B).** Cada fonte da
varredura grava o que mediu no ativo casado por identificador (`uso_por_fonte`: atividade nos
90 dias antes da coleta, a contagem da fonte, a data da coleta); a coleta mais nova da mesma
fonte substitui a anterior, a mais velha não muda nada, a anterior fica na trilha. A ficha
mostra **"Usado nos últimos 90 dias"** para quem lê:

- **Sim** se qualquer fonte mostra atividade;
- **Não** só quando o ativo é coberto (tem identificador técnico da plataforma: `entra_app_id`
  → Entra; `azure_*` → Azure; `databricks_*` → Databricks; `illumio_rotulo_app` → Illumio) e
  **todas** as fontes que cobrem têm coleta sem atividade;
- **Sem informação** nos demais casos: nenhuma fonte cobre, ou alguma que cobre ainda não tem
  coleta. A fonte de janela de 30 dias só grava "com atividade": 30 dias não provam 90.

Com Sim ou Não, a combinação regrava a medição acima com origem `varredura`, marcada como
**combinada** (Sim: a fonte mais recente que mostrou atividade e a data dela; Não: a coleta
mais velha das que cobrem, porque só até ali todas concordam; acessos e pessoas vazios). A
medição combinada é regravada sempre que a combinação muda, mesmo por coleta mais velha de
outra fonte; a declarada só cede à combinação mais nova que ela, e a do CSV do conciliador à
da mesma data ou mais nova. Com Sem informação, a medição não muda. A combinação roda de novo
quando entra ou sai um identificador técnico do ativo (muda quem cobre). Gravar a coleta trava
o ativo, como a ficha: duas importações, ou a importação e a pessoa, não se cruzam.

### 15.4 Importador da varredura (V4)

`python -m app.comandos.importar_varredura --arquivo sugestoes.csv` simula; com `--aplicar`,
grava. Roda como os outros comandos, com a identidade do contêiner e sem segredo. O CSV é `;`,
UTF-8 com BOM e cabeçalho `ativo;alvo;valor;fonte;coletado_em;evidencia`.

- **Ativo:** o código, o id ou um identificador técnico `tipo:valor` que aponte para um ativo
  só, contando os que o próprio arquivo cria. Compartilhado → linha rejeitada, "informe o código".
- **Alvo:** `resposta:<pergunta>` (as mesmas regras do PUT de respostas), `hospedagem` (códigos
  separados por `|`), `tecnologia` (`chave_normalizada` do catálogo; fora dele, "cadastre no
  catálogo primeiro": o importador não cria tecnologia), `dependencia` (JSON `tipo`, `sentido`,
  `outro`, `fluxo`; só `dados` e `infra`, P64), `uso` (JSON do V3) e `identificador`
  (`tipo:valor`, com o formato do V1).
- **Evidência:** até 200 caracteres, sem e-mail, IP (v4 ou v6) nem nada com cara de senha, chave ou token;
  senão, a linha é recusada e a evidência não volta no relatório.
- Aplica o V2 e o V3: nunca sobrescreve gente (abre divergência), respeita o descartado e deixa a
  coleta mais nova valer. **Idempotente:** o mesmo arquivo de novo não escreve nada.
- **Transação por ativo:** o erro de um não impede os outros. **Histórico:** um evento por ativo
  e por rodada (fonte e data), só quando algo novo entrou: "Varredura Databricks de 04/11/2026:
  3 sugestões, 1 divergência".
- **Relatório** sempre, simulando ou aplicando, em `relatorio_<arquivo>.csv`: uma linha por
  linha de entrada, com `resultado` (`sugerida`, `igual`, `substituiu_varredura_anterior`,
  `divergencia_aberta`, `ja_descartada`, `rejeitada`) e `motivo`.

### 15.5 Detalhes da varredura (D1)

A fotografia dos objetos que a varredura encontrou em cada ligação do ativo: catálogos, schemas,
tabelas e views, jobs, pipelines, conexões e volumes, com a data da coleta. **Só leitura:** não
entra em completude, pendência, divergência, selo nem Avaliação. A fonte da verdade continua sendo
a ferramenta (o Unity Catalog, no Databricks). Fonte aceita: `databricks`.

- **Entrada:** pelo comando `python -m app.comandos.importar_detalhes_da_varredura --arquivo
  <csv> [--aplicar]`, separado do importador do V4, ou pela coleta bruta do Databricks (§15.9),
  que também traz o `sentido` de cada objeto (`leitura`, `escrita`, `leitura_e_escrita`; vazio no
  CSV do comando). Não há rota de escrita.
- **Uma coleta por (ativo, fonte):** a mais nova apaga a anterior inteira e insere, na mesma
  transação; a mais antiga é ignorada (`ignorado_mais_antigo`); a mesma de novo é `igual` e não
  escreve nada. Mesma data com outro conteúdo substitui (P69). Duas datas para o mesmo ativo no
  arquivo rejeitam o ativo.
- **Linha rejeitada, o resto segue:** código de ativo ou da outra ponta inexistente, valor fora das
  listas, número que não é inteiro ≥ 0, data fora de AAAA-MM-DD, e-mail ou IP no `nome` ou no
  `detalhe`, objeto repetido na mesma ligação (fica a primeira linha, P68). Mais de 50 mil linhas
  recusa o arquivo.
- **Transação por ativo:** aplicando, o commit vem depois de cada ativo; simulando, só se lê e se
  compara, sem escrita nenhuma. **Relatório** sempre, inclusive com o arquivo recusado: uma linha
  por ativo (`gravado`, `igual`, `ignorado_mais_antigo`, `rejeitado`, também quando todas as
  linhas dele caíram) e uma por linha rejeitada, só com o número, o motivo e o que passou pela
  validação; o que a linha trouxe de errado não volta no relatório.
- **Histórico:** um evento por ativo e por importação que gravou: "Detalhes do Databricks
  atualizados (coleta de 04/11/2026: 2 schemas, 19 tabelas)".
- **Leitura:** quem lê a ficha vê os detalhes. O ativo vê as ligações em que é qualquer uma das
  pontas (P72). A lista de objetos é paginada no back (100 por página), filtra por ligação,
  objeto, schema, ambiente (o que vem sem ambiente não some, P71) e nome sem acento nem caixa.

### 15.6 Importação pela tela (U1)

O superusuário (bandeira `importa_varredura`) sobe pela tela o CSV que a conciliação gera, sem
precisar de quem rode o comando. **As regras são as dos comandos:** o arquivo vai inteiro para o
importador de sugestões (§15.4) ou para o de detalhes (§15.5); a tela não muda nenhuma.

- **O tipo sai do cabeçalho:** `ativo;alvo;valor;fonte;coletado_em` é sugestão;
  `ativo;ligacao;objeto;nome;fonte;coletado_em` é detalhe. Outro cabeçalho, arquivo vazio, acima de
  10 MB, sem `;`, fora de UTF-8 ou ilegível (célula grande demais, aspas sem fechar) recusam o
  arquivo inteiro com a frase do que fazer. O back recusa o corpo acima de 11 MB antes de ler,
  mesmo sem o nginx na frente.
- **Dois passos:** subir sempre **simula** (nada muda nas fichas) e guarda o resultado no histórico.
  **Aplicar** é outro clique, com o arquivo de novo: precisa ser o mesmo (SHA-256), simulado há até
  24 horas e ainda não aplicado. O arquivo não fica guardado no portal; só o relatório.
  A importação bruta (§15.8) é a exceção decidida pelo dono em 20/12/2026: guarda o resultado já
  casado, e aplicar é um clique, sem reenviar o arquivo.
- **O resultado da aplicação vale**, e fica ao lado do da simulação: se o portal mudou entre um e
  outro, os dois podem diferir.
- **Uma aplicação por vez** (trava no banco). Na tela, a aplicação é uma transação só, com cada
  ativo num savepoint: o erro de um não leva os outros.
- **Histórico:** não se apaga. Guarda quem simulou e quando, quem aplicou e quando, as contagens e
  os dois relatórios, que podem ser baixados. Falha inesperada num ativo sai com frase fixa: a
  exceção, que pode trazer SQL e parâmetros, fica só no log.

### 15.7 Planilha de ativos (.xlsx)

Todos que leem o inventário baixam o .xlsx; só o superusuário (`importa_varredura`) sobe. A
planilha tem a aba Ativos (uma linha por ativo), a aba Listas (valores válidos, como lista
suspensa) e a aba Como preencher. O fluxo é o da importação da varredura: simular linha a linha,
e só então aplicar o mesmo arquivo, uma vez, em até 24 horas, um de cada vez.

- **Colunas:** Código e Versão (não editar), Nome, O que faz, Situação, Criticidade, Tempo
  limite de parada, Código na CMDB, Acesso ou suporte, Torre, N2 ou BP, Líder da torre, BP de
  negócio, Owner, Responsável técnico, Responsável de negócio, Família, Fornecedor, Outro canal
  de acesso, Link de acesso ou suporte, Tecnologias, Funções de negócio e Onde roda; depois, uma
  coluna por pergunta do modal de registro (`PERGUNTAS_DO_REGISTRO`), na ordem dela: o2 (e a
  empresa terceira), s4, o3, i8 e i10 (só Sim ou Não; o link da documentação fica fora). A d1 fica
  fora (é das Integrações), e a retirada também. **A planilha só tem campos do modal:** a lista
  das perguntas é a do código, e do catálogo vêm só o texto, as opções e o tipo; a pergunta ativa
  no catálogo que não é do modal não vira coluna. Não há coluna Camada. Ligações, quem usa,
  documentação, identificadores, tecnologias do catálogo, qualidade, uso e os campos do modal
  que mudam a classificação ou as ligações (régua, triagem, produto, gestão, plataforma, roda
  dentro de outro, sistemas que usam, equipamentos, integrações) ficam fora (P140).
- **Planilha antiga:** a coluna que a planilha atual não tem (a Camada, uma pergunta fora do
  modal, restrita ou não, uma pergunta com o texto mudado, uma coluna a mais) é ignorada, nunca
  é gravada e não recusa a linha; o arquivo é aceito. A linha não recusada que a preencheu leva
  um `aviso`. Ele cita o nome só da coluna fixa que saiu (a Camada); se a linha preencheu
  qualquer outra coluna ignorada, o aviso é a frase genérica "Colunas que não fazem parte da
  planilha foram ignoradas.", sem nome nem código, para que o texto de uma pergunta restrita não
  vaze.
- **Várias escolhas:** Funções de negócio (pelo nome) e Onde roda (sem "Sem resposta") vão numa
  célula, separadas por `;`; a ordem, a caixa e o acento não contam. A célula escrita troca todas
  as escolhas, que ficam confirmadas, como na ficha. "Não sei" vale sozinho e marca `funcoes` ou
  `onde_roda`. A célula sem nenhuma escolha (só `;`) recusa a linha. O download só mostra as
  escolhas confirmadas, e a sugestão da varredura não aparece como resposta, como na ficha.
- **Perguntas da ficha:** as opções ficam na aba Listas (a o2 com as opções do modal de
  registro), e toda pergunta aceita "Não sei". Mês vai como aaaa-mm. A pergunta que não vale para
  a natureza do ativo (`so_para_naturezas`) fica cinza no download e é ignorada na subida; na
  linha nova, sem natureza, só valem as perguntas sem `so_para_naturezas`; as outras preenchidas
  saem no `aviso` do item (ignoradas porque o tipo ainda não está classificado). O resto (dispensa,
  herança, opção do SaaS) é conferido pela gravação da ficha e recusa a linha com a frase dela.
- **Complemento:** só a o2 ganha a coluna do complemento (a empresa terceira), logo depois
  dela, mesmo que o catálogo dê complemento a outra pergunta. A ficha grava
  resposta e complemento juntos: a parte que a linha não muda vai como está gravada, e o
  complemento sem resposta (na linha e no portal) recusa a linha. Na o2, "Não sei" no complemento
  marca `empresa_terceira`.
- **Perguntas restritas:** a coluna só vem no download para os papéis que leem a pergunta na
  ficha (`pode_ver`, `restrita_a`). Na subida, a linha que preenche a coluna de uma pergunta do
  modal restrita que o papel de quem sobe não lê é recusada com frase genérica, sem o texto nem
  o id da pergunta; a célula vazia não recusa. A restrita fora do modal não é coluna da planilha:
  é ignorada, como na planilha antiga.
- **Linha com Código:** atualiza o ativo por `editar_registro`, com versão, histórico e autor; só
  as colunas que a linha muda vão no pedido. Célula vazia mantém o valor. "Não sei" marca o
  campo (colunas que aceitam: criticidade, tolerância, acesso, torre, N2, líder, BP, técnico,
  negócio, família, fornecedor, funções e onde roda); "Não se aplica" vale no BP de negócio e no responsável de negócio. O que falta no
  registro depois da mudança fica como pendência da ficha e não recusa a linha. O nome de
  ativo que existe não muda pela planilha (a linha é recusada se mexer nele).
- **Linha sem Código:** cria o ativo por `registrar_completo`. Exige só Nome e O que faz, como
  o modal (o banco não aceita ativo sem descrição). A camada de arquitetura é a que o registro
  calcula, e a reclassificação a acerta. Torre, Owner e o resto ficam como pendência na ficha. A classificação nasce "a confirmar" (régua e gestão em
  "Não sei", ativo na fila), e a situação fica sem resposta se a linha não a traz.
- **Versão diferente da do portal** (alterado depois do download): só aquela linha é recusada, com
  o motivo. Valor fora das listas, torre ou N2 desconhecidos, nome repetido, código que não existe
  ou repetido, e e-mail fora do cadastro de pessoas também recusam só a linha. A aplicação só roda o que a simulação
  aprovou: a linha recusada na simulação continua recusada, e o ativo que mudou de versão depois
  dela é recusado ("simule de novo"), sem gravar. A simulação guarda a mudança resolvida de cada
  linha; se o catálogo, as listas ou as pessoas mudarem e a linha se resolver diferente, ela é
  recusada na aplicação.
- **Pessoas:** por e-mail ou por nome, com a regra do responsável técnico (o e-mail acha a
  pessoa; só o nome acha entre as pessoas sem e-mail ou cadastra; "Nome <e-mail>" cadastra com
  e-mail). O Owner segue a mesma regra (CA-403): qualquer pessoa do cadastro, ou nome com e-mail
  opcional (`owner_informado`); a lista de Owners não vale mais na planilha.
- **Sem mudança (CA-380, CA-399):** a planilha baixada e subida sem mexer não altera nada, com
  todas as colunas: a simulação e a aplicação dão `sem_mudanca` em cada linha, sem nova versão
  nem histórico.
- **Proteção:** texto que parece fórmula sai com apóstrofo no download e no relatório
  (`celula_de_planilha`), e a leitura tira o apóstrofo. Fórmula da planilha vale pelo último valor
  calculado. Os cabeçalhos das abas Ativos e Listas vão sempre como texto. O valor exportado que
  volta igual não muda nada. Limites: 10 MB e 2000 linhas de dados.

### 15.8 Importação bruta da varredura (1A)

Decisões do dono de 20/12/2026 (Q1 e Q2). Quem tem `importa_varredura` sobe pela aba Varreduras os
arquivos da coleta **como vieram** do Databricks, da Azure, do Entra e do Illumio: a pasta inteira
ou vários arquivos viram **uma importação**. Nenhum ativo novo é criado; só os já cadastrados
recebem dado, nas etapas 2 a 4. Na 1A o portal recebe, lê e conta; não grava dado de plataforma.

- **O tipo sai do cabeçalho.** Separador `;` (com BOM e aspas) ou `,`. Vale o tipo de mais colunas
  entre os que cabem; dois de mesmas colunas desempatam pelo começo do nome do arquivo
  (`az_recursos_todos` e `az_recursos_sem_tag_de_aplicacao`). O arquivo conhecido que a importação
  não usa (`dbx_colunas`, `az_custo_por_recurso_30d`…) é **não usado** e não se envia; o
  desconhecido e o do Illumio regravado pelo Excel (a linha inteira numa célula) são **recusados**
  com a frase do que fazer. Sem nenhum arquivo usado, a importação não é criada.
- **Data da coleta:** todo arquivo usado tem a sua, ou a da importação. Sem nenhuma, a tela
  pergunta: o portal não a inventa. Data no futuro é recusada.
- **Em partes de 8 MiB**, em ordem, cada uma com o seu SHA-256. A identidade do arquivo é o SHA-256
  dos hashes das partes, declarado ao criar e conferido no fim ("o arquivo mudou durante o envio").
  A parte repetida com o mesmo hash não muda nada (retomada depois de uma queda); fora de ordem ou
  com outro conteúdo é recusada com a parte esperada. Só quem criou a importação envia as partes.
  Limites: 2 GiB por arquivo, 100 arquivos por importação, linha de até 1 MiB.
- **Leitura em fluxo:** cada parte é lida quando chega, sem juntar o arquivo. A linha cortada entre
  duas partes (dentro de aspas, ou no meio de um caractere) é lida uma vez, com a parte seguinte:
  só esse pedaço de linha fica guardado enquanto o envio anda, e se apaga quando o arquivo termina,
  falha ou para.
- **Repetição:** o mesmo arquivo duas vezes na mesma importação é avisado ("repetido de …") e lido
  uma vez só. O arquivo que já entrou numa importação aplicada é avisado e lido de novo (para que
  uma sugestão de identificador confirmada depois leve os dados ao ativo, Q3).
- **Defeito do conteúdo** (não é UTF-8, aspas sem fechar, célula grande demais, cabeçalho diferente
  do que a tela leu, linha longa demais) faz o arquivo e a importação **falharem**, com o motivo:
  nada se aplica, e o resultado guardado se apaga. Envio parado por mais de 24 horas também falha.
   A limpeza roda sozinha a cada 5 minutos enquanto o app está no ar. O cabeçalho guardado
   não traz o nome de coluna que o portal não lê, e a coluna lida repetida recusa o arquivo.
- **Só número para o que não casa:** o relatório traz, por arquivo, as linhas lidas, as casadas, as
  por nome parecido, as compartilhadas, as sem correspondência, as rejeitadas e as **ignoradas**
  (§15.12), estas também por motivo. Nenhum valor de linha sem par vai para o relatório, o resumo
  ou o banco.
- **O resultado já casado fica guardado** só o que cada ativo recebe, sem o arquivo, sem linha sem
  par e sem dado pessoal (texto com e-mail ou IP descarta o achado), até aplicar ou por 24 horas
  depois do fim da leitura. **Aplicar é um clique**, uma vez, dentro desse prazo e uma aplicação por
  vez (a trava de §15.6); depois o resultado guardado se apaga. O histórico (resumo e relatório)
  fica.

### 15.9 Coleta bruta do Databricks (etapa 2)

Os cinco arquivos do Databricks que a importação bruta (§15.8) usa: `dbx_tabelas`, `dbx_jobs`,
`dbx_pipelines`, `dbx_uso_tabelas_90d` e `dbx_linhagem_tabelas_90d` (este passa de 1 GB e é lido em
fluxo como os outros). A data da coleta é a do nome da pasta (`AAAAMMDD-HHMM`): o manifesto do
Databricks não a traz.

- **Casamento:** o schema casa pelo `databricks_schema` (`catalogo.schema`) ou pelo
  `databricks_catalogo` do ativo, e o nome do schema pode sugerir identificador (nome parecido,
  §15.2). O GUID em `usuario` ou `executaComo` é um aplicativo e casa pelo `entra_app_id` (A4). A
  pessoa nunca casa: vira só contagem ("uso de pessoa", "execução sem aplicativo").
- **Detalhes (§15.5), com o sentido:** cada ativo casado recebe o schema, as tabelas e views, os jobs
  e os pipelines que tocam os schemas dele, com acessos, pessoas e aplicativos distintos em 90 dias,
  execuções, última execução e resultado. O **sentido** (`leitura`, `escrita`,
  `leitura_e_escrita`) vem da linhagem (origem é leitura, destino é escrita) e da ação do uso por
  lista fechada, sem caixa: `SELECT`/`READ` leem; `INSERT`/`UPDATE`/`MERGE`/`DELETE`/`WRITE`/`CREATE`
  escrevem; outra ação conta o acesso e não dá sentido (A3). Pessoas e aplicativos distintos são o
  maior número numa mesma ação, porque não se guarda quem. A coleta nova troca a anterior inteira de
  (ativo, databricks), como no CSV do conciliador, que segue aceito sem a coluna `sentido`.
- **Outra ponta (P145, decidida em 23/12/2026):** a plataforma da varredura é o único ativo não
  desativado marcado na ficha com o identificador "Varredura · Plataforma da coleta" =
  `databricks`; o nome do ativo não conta. Com ela, os detalhes apontam para ela e cada ativo
  gravado ganha uma dependência `dados` **a confirmar** com ela (fonte `varredura:databricks`, a
  data da coleta e a evidência só com contagens, como "1 job, 3 tabelas de leitura na coleta de
  04/11/2026"). O sentido vem dos detalhes: leitura vira plataforma → ativo; escrita, ativo →
  plataforma; os dois, duas ligações; nenhum detalhe com sentido, plataforma → ativo. Marcar a
  plataforma depois liga os detalhes já gravados e sugere, sem nova importação. Sem marca ou com
  duas, nada é sugerido e o resumo conta "ligações sem o ativo Databricks". Tirar a marca não
  desfaz nada (P190). Só quem tem `mantem_identificadores` põe ou tira a marca: ela mexe em todos
  os ativos com detalhes do Databricks, e o Owner do ativo recebe 403. Marcar é tudo ou nada: se
  uma sugestão não pode ser gravada, a marca não entra (422). O detalhe que ficaria igual a outro
  já gravado (mesmo objeto e o texto novo) fica como veio.
- **Ligação entre ativos:** a linhagem entre schemas de dois ativos diferentes vira uma dependência
  `dados` **a confirmar** (fonte `varredura:databricks`, com a data da coleta e a evidência "N
  tabelas, M eventos em 90 dias", contando as tabelas de origem e de destino), uma por par. A
  descartada não volta; a declarada fica `igual`. A ponta sem ativo só conta. A coleta mais velha
  que a dos detalhes já gravados da origem não sugere nada.
- **Uso em 90 dias:** cada ativo coberto (com schema na coleta) ganha o uso da fonte `databricks`
  (§15.3): com acesso, execução ou evento de linhagem é "sim"; sem nenhum, "não". O número é o de
  acessos às tabelas mais as execuções dos jobs, cada um contado uma vez por ativo (o evento de
  linhagem só diz que houve uso). O ativo só de aplicativo ganha o "sim" quando executa ou acessa;
  sem atividade, nada (a fonte não o cobre). A coleta mais velha não mexe no uso.
- **Nunca lidos:** o usuário de pessoa, `ultimoUsuario`, `criadoPor`, `owner`, `atualizadoPor`,
  `origemCaminho`, `storageLocation`, `comentario`, `descricao` e `tags`. A ação entra só pela
  lista fechada (a de fora vira `outra`). O id do job é número e o do pipeline é GUID; o resultado
  só entre os estados do Databricks Jobs. Nome de job ou pipeline com e-mail, IP, caminho, URL,
  `@`, `servidor:porta` ou nome de domínio fica de fora e o objeto aparece como "job <id>". Quantidade vazia, com sinal, decimal ou
  acima de 2.147.483.647 recusa a linha; data fora do ISO 8601 fica vazia.
- **Limite do job:** o job que chega a um schema só pela linhagem leva o nome e as execuções do
  `dbx_jobs` quando o aplicativo que o executa casou com algum ativo; senão aparece como "job <id>"
  (a linha sem ativo não fica guardada, Q1).

### 15.10 Azure e Entra ID nas varreduras brutas (etapa 3)

Lidos pela importação bruta (§15.8); casam pelo identificador técnico (`azure_tag_aplicacao`,
`azure_grupo_de_recursos`, `entra_app_id`) ou pelo nome parecido (sugestão, §15.2). Nunca lidos:
`tagDono`, host, FQDN, `endpoint`, `nomeComputador`, IP, e-mail, `owners`, o `id` do recurso e a
assinatura. Nenhum ativo é criado. Nome de recurso com ponto (host) recusa a linha, menos o do
recurso auxiliar, que é ignorado (§15.12); grupo de recursos com ponto vale, menos o que tem cara de
domínio (termina num TLD da IANA, num nome de rede interna como `.local`, ou em ponto) ou IP,
que recusa a linha; região e tipo ARM fora do formato da Azure ficam de fora; a tag de aplicação só serve
para casar e não é guardada; o nome do aplicativo do Entra fica na importação só como resumo (hash), nunca em texto.
Os arquivos da Azure de uma importação são de **uma coleta só** (a mesma data), e os do Entra ID
também: data diferente é recusada ao criar a importação.

- **Onde roda (CA-463).** Cada recurso casado dos arquivos `az_recursos_todos`, `az_web_apps`,
  `az_vms`, `az_bancos_de_dados`, `az_aks` e `az_storage` (a tag de aplicação decide antes do
  grupo de recursos; o tipo é o do tipo ARM completo, e o que não é web app, VM, banco, AKS ou
  storage é "outro recurso") entra nos **detalhes da Azure** do ativo (nome, tipo, grupo, região,
  ambiente pela tag) e gera a sugestão **"Nuvem Aegea (Azure)"**, com a evidência "7 recursos na
  Azure (2 web apps, 1 banco, 4 outros recursos)". O mesmo recurso em dois arquivos é um só.
  A coleta mais nova troca os detalhes inteiros (§15.5); onde roda declarado não é trocado, abre
  divergência.
- **Envia e recebe (CA-464).** `az_appinsights_dependencias_30d` (origem → alvo),
  `az_dados_movimentos` e `az_logicapps_conectores` (pelo `sentido`: leitura, o alvo envia;
  escrita ou execução, inclusive o "chama pipeline" do `ExecutePipeline`, recebe; outro valor
  recusa a linha) e `az_mensageria` (o namespace envia
  a cada consumidor nomeado, até 200). A ponta casa **só pelo nome do recurso que a mesma importação já
  casou**: nem tag, nem grupo, nem nome parecido; endereço IP nunca é nome de recurso, e nomes que
  casam em ativos diferentes não escolhem um (compartilhado); o recurso que só casa por
  sugestão deixa a ligação guardada até a confirmação (§15.2, P178). Só as duas pontas casadas, em
  ativos diferentes, viram uma **ligação de dados a confirmar** (`varredura:azure`), uma por par, com a evidência "App Insights: 1.234
  chamadas, 5 falhas em 30 dias; Data Factory: 3 atividades". Ponta sem ativo é só contagem; a
  ligação descartada não volta.
- **Ordem dos arquivos.** As ligações só são lidas depois dos arquivos de recurso da mesma
  importação, e os logins por nome depois do `entra_service_principals`: antes deles a parte é
  recusada (409, "Envie antes o arquivo …"). Sem esses arquivos na importação, as pontas por
  nome não casam.
- **Login do ativo (CA-465).** `entra_signins_por_aplicacao_30d` traz logins com sucesso e com
  falha por **nome do aplicativo**, que casa pelo aplicativo de mesmo nome do
  `entra_service_principals` da mesma importação (nome de dois ativos não casa);
  `entra_sp_ultima_atividade` traz o último login pelo `appId`. A ficha mostra sucesso, falha,
  período, último login e a data da coleta; vários aplicativos do ativo somam, e vale o último
  login mais recente. Contagem que não veio fica sem informação (não vira zero); o período vale
  escrito como `D30`, `30`, `30 dias` ou por extenso ("últimos 30 dias", com um número só); fora
  de 1 a 90 dias recusa a linha; último login depois da data da coleta não vale. A coleta mais nova
  substitui a anterior inteira (a mais velha não muda nada) e a troca fica na trilha. **Pessoas distintas: sem informação** (decisão do dono, Q4).
  Nada de pessoa é lido.
- **Uso em 90 dias (CA-466),** pela regra de §15.3: o Entra diz **sim** com login com sucesso
  num período de até 90 dias ou último login até 90 dias antes da coleta, e **não** só pelo
  último login de mais de 90 dias; sucesso zero em 30 dias não diz nada. A Azure só diz **sim**,
  pelas chamadas do App Insights: as que o ativo fez mais as que recebeu, e a chamada entre dois
  recursos do mesmo ativo conta uma vez.

### 15.11 Coleta bruta do Illumio (etapa 4)

O `TrafficData*.csv` (vírgula, 59 colunas) é o tipo `illumio_trafego`. Do arquivo só se leem a
aplicação de origem e a de destino, a porta, o protocolo, os fluxos, o volume (`Bytes In` +
`Bytes Out`) e a primeira e a última detecção. **IP, lista de IPs, nome, host, usuário, processo,
FQDN, contas e tenants nunca são lidos para gravar** nem vão para log.

- **Casamento:** a aplicação casa com o ativo pelo identificador `illumio_rotulo_app` (1B); sem ele,
  o nome parecido só gera a sugestão de identificador (Q3). Ponta sem aplicação (lista de IPs,
  máquina sem rótulo, ou o rótulo igual ao nome da máquina daquela ponta) e nome de
  infraestrutura sem ativo (controlador de domínio, impressão) são só contagem.
- **Ligação:** entre dois ativos diferentes, uma dependência `dados` **a confirmar**, origem →
  destino (quem abre a conexão → quem recebe), uma por par de ativos (rótulos que casam com os
  mesmos dois ativos somam), fonte `varredura:illumio`, data da coleta e evidência como
  "443/TCP, 1433/TCP e mais 2 portas; 1.237 fluxos; 12,3 MB; 15/09/2026 a 09/12/2026" (as três
  portas de mais fluxos; contagem acima de 1 milhão abreviada, "1,2 mi", "3,4 bi"). A porta de
  serviço conhecida (`PORTAS_DE_SERVICO`) vai pelo número; as outras, pela faixa (`0-1023`,
  `1024-49151`, `49152-65535`), para o par ter poucas chaves mesmo numa varredura de portas. O
  protocolo só vale da lista (TCP, UDP, ICMP, ICMPV6, GRE, ESP, AH, SCTP, ou o número deles). A
  descartada não volta; a já declarada fica `igual`. A mesma aplicação nas duas pontas não liga.
- **Uso (CA-469):** cada ponta casada recebe o uso da fonte `illumio`: com atividade se a maior
  detecção é de até 90 dias antes da coleta, sem atividade se mais velha; acessos = soma dos
  fluxos, com o teto do `bigint`. Sem data de detecção, nada é gravado. Detecção depois da data
  da coleta conta como uso (o Illumio a registrou; a exportação é que é mais nova que a data
  informada). A combinação é a de §15.3.
- **Datas:** ISO 8601 ou mês/dia/ano, com a hora opcional (a tela em inglês do Illumio). Data
  que não se reconhece, primeira depois da última, ou depois de amanhã (o dia da leitura e um de
  folga para o fuso) conta como `data_nao_reconhecida`: a linha liga e soma fluxos, mas não
  entra no período nem decide o sim/não do uso. Sem a última detecção, a primeira prova tráfego
  naquela data (vale para o "sim"), mas o "não" fica sem prova: o ativo com alguma linha assim e
  sem tráfego recente não recebe uso do Illumio.
- **Linha rejeitada:** `Num Flows` sem número inteiro (ponto de milhar não é aceito; até 18
  dígitos), aplicação com e-mail, IP, nome de máquina com domínio ou usuário de domínio
  (`DOMINIO\usuario`) no texto, rótulo acima de 255 caracteres. O salvo de novo pelo Excel e o
  arquivo repetido são da importação bruta (§15.8).

### 15.12 Linha ignorada e linha rejeitada nas varreduras brutas

A linha **rejeitada** está errada ou não pode ser lida; a **ignorada** está certa, mas não diz nada
sobre um sistema, e o portal a descarta de propósito. Nenhuma das duas muda as fichas; o resumo e
o relatório contam a ignorada à parte (`ignoradas`); o resumo também por motivo, numa frase fixa
do portal e sem valor da linha (CA-475):

| Arquivo | Linha ignorada | Motivo |
|---|---|---|
| `dbx_linhagem_tabelas_90d` | as duas pontas são arquivo no storage (`PATH`, ou vazia sem tipo), sem tabela | Arquivo no storage, sem tabela |
| `az_dados_movimentos` | atividade `ExecutePipeline` sem `alvo` (pipeline chamando pipeline; com `sentido` vazio ou aceito no §15.10, como o "chama pipeline" da coleta) | Pipeline chamando pipeline, sem destino |
| `az_recursos_todos` e os de recurso | tipo auxiliar (placa de rede, DNS privado, extensão de VM ou do Arc, snapshot, chave SSH, versão de imagem) com ponto no nome | Recurso auxiliar da Azure |
| `az_appinsights_dependencias_30d` | o `alvo` é só endereço IP (v4 ou v6, com ou sem porta) | Destino só com IP |
| `entra_signins_por_aplicacao_30d` | sem `appDisplayName` | Login sem nome do aplicativo |

A linha ignorada precisa ter o resto certo: sem a fábrica, sem a origem da dependência ou com tipo
de tabela nas pontas da linhagem, ela continua rejeitada. São lidos: nome de tabela do Databricks
com acento (símbolo e espaço recusam a linha, CA-472; catálogo ou schema com acento não casa,
P168), número do Databricks escrito como decimal zero ("12.0" vale 12; "12.5" e "1.000" não,
CA-473), o período do Entra por extenso (CA-471) e o grupo de recursos com ponto (CA-474).

## 16. Inventário de Agentes de IA

Um módulo separado dos ativos: agente de IA não é ativo, não tem ficha de ativo, selo nem
completude. As regras estão em `inventario-ia/`, nesta ordem de precedência:

1. `inventario-ia/05-regras-de-negocio.md` (origem, recorte, responsável, alertas, lacunas,
   indicadores) e `inventario-ia/06-upload-e-importacao.md` (estados, avisos, rejeição, troca
   atômica);
2. `inventario-ia/03-arquivos-de-entrada.md`, com `inventario-ia/referencia/parser_referencia.py`
   valendo quando os dois discordarem (o parser foi executado contra os arquivos reais);
3. as consultas de `inventario-ia/banco/consultas.sql`, que dão o número de cada tela.

Onde o pacote diverge do portal, vale o portal (`PENDENCIAS.md`, IA-V). Os cálculos de tempo usam a
data de referência da importação ativa do inventário, nunca a data do dia.
