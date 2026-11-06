# Prompt de revisão para o Codex

Cole a cada PR, com o diff e o pacote `docs/handoff/` disponíveis. A revisão
**não** reescreve o PR: aponta achados com severidade, arquivo e linha, e o que
fazer. Peça para a revisão medir em vez de afirmar: rodar o teste, contar a
consulta, ler o import.

---

Revise este PR do `back-painel-tecnologia` (FastAPI) contra a especificação em
`docs/handoff/` e as regras do `CLAUDE.md`. A etapa é a **[número e nome do
`PLANO-DE-ENTREGA.md`]**.

Para cada achado, informe:

- **severidade:** alta (regra errada, falha de segurança, dado inventado, perda
  de dado), média (cenário sem teste, permissão sem teste, consulta N+1,
  divergência com `API.md` sem registro) ou baixa (nome, comentário, estilo);
- **arquivo:linha**;
- **o que está errado**, com o trecho da especificação que diz o certo;
- **como provar**: o teste que falharia ou o comando que mostra.

**O que conferir, nesta ordem:**

1. **Regra.** Cada regra tocada bate com `REGRAS-DE-NEGOCIO.md` e com a função
   de mesmo nome em `referencias/regras-do-prototipo.js`? Atenção especial a:
   - a precedência `campo → dentro → uso → quem` da natureza;
   - "não sei" levando à fila;
   - a contagem 0–1 / 2 / 3–4 da profundidade;
   - a aplicabilidade das perguntas por nível, natureza e gestão, e as
     dispensas com motivo;
   - os derivados: nunca da triagem `padrao`, e nunca sobrescrevendo resposta
     declarada;
   - a assinatura das divergências;
   - os bloqueios e motivos do selo;
   - a reclassificação só mudando a classificação na aprovação.
2. **Dado inventado.** Algum caminho grava resposta, triagem ou gestão com
   origem `declarada` sem uma pessoa ter respondido? A carga declara algo?
3. **Permissão.** Toda rota nova tem a dependência de `PERFIS-E-PERMISSOES.md`
   e teste dos três casos (pode, não pode, fora do escopo)? A regra do aprovador
   do selo está no domínio? Quem pede pode decidir o próprio pedido?
4. **Segurança e infra.** Apareceu senha, chave, connection string com segredo
   ou client secret, em código, `.env.example`, teste ou documentação? Variável
   nova que a infra não entrega? `SessaoDoPedido` em toda rota? CSRF na
   escrita? Mensagem de erro que ecoa id ou revela regra para quem é de fora?
5. **Banco.**
   - A migration é nova (nunca editar aplicada)?
   - Concede `painel_app` só o necessário?
   - A trilha está protegida?
   - `test_schema_bate_com_migration` cobre a tabela?
   - Os índices seguem as consultas?
   - Ela roda sem superusuário (Postgres gerenciado)?
6. **Camadas.** O `dominio/` importa banco, FastAPI ou Azure? Há nome privado
   atravessando arquivo? `test_as_camadas_sao_respeitadas` passa?
7. **Uma base só.** Alguma leitura monta `where` próprio em vez de
   `filtros_sql`? Os números de telas diferentes podem divergir?
8. **Testes.** Os cenários do `PLANO-DE-TESTES.md` desta etapa estão todos lá?
   O teste de propriedade compara com uma tabela-verdade independente (e não
   com a própria função)? Usa relógio injetado?
9. **Contrato.** O que mudou em relação a `API.md` está registrado? E o que o
   front espera e a regra proíbe foi para `PENDENCIAS.md`?
10. **Comentários.** Registram decisão e invariante, ou narram o código?
    Algum ficou falso depois da mudança?

Termine com um veredito (**aprovar**, **aprovar com ajustes baixos** ou
**pedir mudanças**) e a lista dos achados de severidade alta.
