# Histórico

Decisões e mudanças que valem lembrar. Uma entrada nova no topo:
`AAAA-MM-DD | área | o que mudou | por quê | PR ou commit`.

2026-12-03 | ativos, organização | Etapa final do "Sem quem usa": a API deixa de receber e devolver áreas (registro, classificação, ficha, base, busca, agrupar=area) e perde as rotas de Áreas em Organização; o PATCH da paisagem passa a recusar `areas` | áreas saíram do sistema; as tabelas `area` e `ativo_area` e os dados ficam, e o pedido de reclassificação grava `areas = []` porque a coluna é obrigatória | branch refactor/api-sem-areas
2026-12-03 | ci | O workflow dos gates roda de novo quando entra ou sai o rótulo `duplicacao-aceita` e pode ler quem o pôs | A repetição necessária passa a ser aceita por quem revisa, não pelo autor (kit 0.7.6) | branch chore/gates-duplicacao-aceita
2026-12-03 | ativos | Funções de negócio (Para que serve) passam a ser obrigatórias fora do componente no registro e no PUT /funcoes; na Camada 1 viram "Faltando" e contam na completude (sete campos); uma só checagem (`conferir_funcoes`) serve registro, ficha e dependências | o mapa de capabilities depende delas; os ativos antigos sem função ficam com pendência e não aprovam selo novo até alguém escolher (o selo vigente não cai), mas concluir, reclassificar e aprovar não exigem | branch refactor/funcoes-obrigatorias
2026-12-02 | ativos | "Quem usa (áreas)" deixa de ser exigido no registro, conclusão, reclassificação e aprovação; `areas` opcional, nula preserva os vínculos; Camada 1 marca `area` como não se aplica | o dono do produto tirou as áreas do sistema; funções de negócio (mapa de capabilities) ficam como o único "para que serve". Dados e `ativo_area` ficam; a API perde o campo numa etapa final | branch refactor/sem-quem-usa-back

2026-12-02 | ci | Liga os gates do kit de engenharia (v0): `quality-gates.toml`, workflow com Postgres e Azurite, contratos do import-linter no `pyproject.toml` | `app.esquemas` ficou fora do contrato de camadas: sem `__init__.py` o import-linter não o enxerga, e o teste das camadas segue cobrando | branch chore/quality-gates
