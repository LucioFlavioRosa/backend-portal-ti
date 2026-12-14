# 03 · Contrato da API — `POST /api/ativos` estendido

Esta é a **direção** do contrato. Os nomes de campo abaixo foram conferidos contra `app/esquemas/ativos.py` em
`9b16b24`. O que não está conferido vem marcado com **(confirmar no código)**: confirme lendo, ajuste este
arquivo na base (RU-0) e siga. Nenhuma migration, nenhuma biblioteca nova.

## Por que estender o `POST /api/ativos`

- A especificação (`API.md`, "Registro") já descreve esta rota como a **conclusão**, que "grava tudo numa
  transação". Estender é a menor mudança que cumpre o pedido.
- Encadear no front várias chamadas (registrar, depois `PATCH /paisagem`, `PUT /respostas/{id}`…) **não é
  atômico**: uma falha no meio deixaria um ativo pela metade. Fica descartado.
- O modo `confirmar` e o `reclass` usam outras rotas e não mudam.

## O corpo

Tudo que `RegistroDeAtivo` tem hoje continua igual (`nome`, `descricao`, `instancia_propria`,
`respostas_do_registro`, `modelo_gestao`, `produto`, `triagem`, `situacao`, `ferramenta_id`,
`sistemas_que_usam`, `torre_id`, `funcoes`, `hospedagens`). **Entram campos opcionais**, todos com padrão que
reproduz o comportamento de hoje quando ausentes:

```jsonc
{
  // ... campos de hoje ...

  // Paisagem da Camada 1 (os mesmos nomes e regras de PaisagemEdicao / editar_paisagem)
  "n2_id": "string | null",
  "criticidade": "Crítica | Alta | Média | Baixa | null",
  "tolerancia": "valor do dicionário | null",
  "cmdb_codigo": "string | null",
  "acesso_suporte_url": "http(s) sem usuário e senha | null",
  "responsavel_negocio_id": "uuid | null",
  "responsavel_negocio_informado": { "nome": "string", "email": "string | null" },

  // Respostas das camadas 2 a 5, uma por pergunta do catálogo (as mesmas regras de PUT /respostas/{id})
  "respostas_da_ficha": [
    { "pergunta_id": "o2", "valor": "Equipe interna da Aegea", "nao_sei": false, "complemento": null }
  ],

  // Ligações de dados do ativo novo. A origem é sempre o ativo que está nascendo (não existe id ainda)
  "ligacoes": [
    {
      "sentido": "recebe | envia",
      "destino_id": "uuid do ativo do inventário | null",
      "destino_externo": "nome do sistema externo | null",
      "meio": "...", "frequencia": "...", "mantido_por": "...",
      "situacao": "ativa", "observacao": "..."
    }
  ],
  "sem_dados": false
}
```

Regras do corpo:

1. **Nenhum campo de natureza.** O servidor recalcula; `extra` segue proibido (o `RegistroDeAtivo` já recusa
   campo desconhecido com a frase de hoje).
2. **Responsável técnico não vem no corpo**: é quem registra (como hoje).
3. `respostas_da_ficha`: sem `versao` (toda resposta é nova, versão 0 por dentro). Sem `pergunta_id` repetido
   (422). Cada item passa pelas **mesmas** conferências de `responder`: pergunta existe e não está retirada;
   é visível para o perfil (**restrita é 403 e nada é gravado**); vale para a natureza calculada e não está
   dispensada; o valor é de uma das opções (`conferir_respostas`); só aceita `complemento` onde cabe.
4. `ligacoes`: o servidor monta `origem_id`/`destino_id` a partir de `sentido` e do id do ativo novo e passa
   cada ligação pela **mesma** conferência de `conferir_ligacao`. Para sistema externo, o ativo novo é a
   origem e `sentido_externo` recebe o valor de `sentido`. Ligação para o próprio ativo é impossível aqui.
   `sem_dados = true` com ligações de dados é 422. Teto de linhas: o de `DependenciasEdicao` se existir; se
   não, **50**, e registre uma pendência `decisao`.
5. `n2_id` precisa pertencer à `torre_id` enviada; sem `torre_id` ou de outra torre é 422 "Escolha um N2 da
   torre deste ativo." (a frase de `editar_paisagem`).
6. `responsavel_negocio_informado` por perfil não superusuário e pessoa não cadastrada: **403** "escolha uma
   pessoa da lista", como na paisagem.
7. `cmdb_codigo` tem só o limite de tamanho de `editar_paisagem` (`CMDB_MAXIMO`). Com gestão `isolada` a
   Camada 1 marca o campo como "não se aplica": a **tela** não pergunta; o servidor não precisa recusar.

## A transação

Uma única `SessaoDoPedido`. A ordem:

1. `registrar` (o que `POST /api/ativos` faz hoje: calcula natureza, camada e profundidade, grava a triagem
   com as origens, registra o evento `registrado`, torna a pessoa responsável técnico).
2. Paisagem (`n2_id`, criticidade, tolerância, CMDB, link, responsável de negócio).
3. Respostas da ficha, em ordem estável por `pergunta_id`.
4. Dependências: as ligações e a marca `sem_dados`.
5. `reaplicar_derivados` e `ligar_respostas_anteriores` **uma vez** no fim.
6. Montar a `Ficha` **uma vez** e devolvê-la.

**Reaproveite, não copie.** Hoje `editar_paisagem`, `responder` e `manter_dependencias.salvar` gravam e depois
montam a ficha (`montar_ficha`). Extraia de cada um o miolo que **grava** (sem montar a ficha) e faça os
três e o registro completo chamarem esse miolo; o comportamento público de cada um não pode mudar (os testes
atuais ficam verdes sem edição). Busque antes de criar: `codegraph_search` com três palavras do negócio e
`check_duplication` em cada função nova (AGENTS.md).

Cuidados que o código de hoje já impõe (cada um vira teste):

- `salvar` só apaga as ligações **declaradas neste ativo** e deixa as que nasceram de resposta (por exemplo, o
  vínculo de infraestrutura que a resposta `s4 = SSO pelo Microsoft Entra ID` cria): as duas coisas convivem,
  em qualquer ordem.
- `carimbar` soma a `versao` do ativo a cada gravação: a `Ficha` devolvida traz a versão final, e o front
  não deve reaproveitar a versão do corpo.
- Um ativo recém-registrado não tem selo: a quebra de selo (`quebrar_selo`) não pode gerar evento de "selo
  quebrado" aqui (CA-209).
- Ordem das conferências: valide **tudo** antes de gravar o que der (corpo, permissões, dicionários, perguntas,
  ligações). Se algo falhar depois da primeira gravação, a exceção desfaz a transação inteira: o teste de
  atomicidade prova isso com contagem de linhas antes e depois (CA-202).

## Respostas

- **201** com a `Ficha` completa, como hoje.
- **401** sem sessão; **403** sem permissão para registrar, fora do escopo, pergunta restrita ou responsável
  novo por perfil sem direito; **404** `NaoEncontrado` (ativo escolhido em `destino_id` que não existe
  **(confirmar no código; é o que `PUT /dependencias` faz hoje)**); **409** `Conflito` (nome repetido, como hoje); **422** `RegraViolada` (mensagem em português que
  diz o que fazer, não o que o banco disse).
- Mensagens e códigos de cada bloco são **os dos casos de uso individuais**, não frases novas (CA-204).

## O que o front lê para montar a tela (rotas que já existem)

| Para que | Rota |
|---|---|
| Aviso de nome parecido e de tecnologia | `POST /api/registro/identificacao` |
| Natureza calculada, o que falta, "não sei → fila", produto digital | `POST /api/registro/funil` |
| Profundidade prevista | `POST /api/registro/profundidade` |
| Dicionários (naturezas, gestões, hospedagens, criticidades, tolerâncias, profundidades) | `GET /api/dicionarios` |
| Perguntas, opções e dispensas | `GET /api/perguntas` |
| Torres, N2 (com `owner`), líder | `GET /api/organizacao` |
| Funções de negócio | `GET /api/funcoes` |
| Pessoas e sugestões | as que `CampoDePessoa` já usa |
| Ativos do inventário (principal, plataforma, quem usa, ligação) | as que `EscolherAtivo` já usa |

## Entrega ao front

Ao fim da RU-2, exporte o OpenAPI da branch para `..\pacote-registro-unico\saida-do-back\openapi.json` (o
front gera `src/api/schema.d.ts` a partir dele). Rode a API como o `README.md` manda (no Windows, em contêiner,
por causa do `uvloop`). Se não conseguir exportar em duas tentativas, não insista: escreva em
`saida-do-back\LEIA-ME.md` o que faltou e registre a pendência.
