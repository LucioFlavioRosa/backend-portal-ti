# Histórico

Decisões e mudanças que valem lembrar. Uma entrada nova no topo:
`AAAA-MM-DD | área | o que mudou | por quê | PR ou commit`.

2026-12-02 | ci | Liga os gates do kit de engenharia (v0): `quality-gates.toml`, workflow com Postgres e Azurite, contratos do import-linter no `pyproject.toml` | `app.esquemas` ficou fora do contrato de camadas: sem `__init__.py` o import-linter não o enxerga, e o teste das camadas segue cobrando | branch chore/quality-gates
