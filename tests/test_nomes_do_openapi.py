"""Os nomes dos esquemas do OpenAPI não se repetem entre módulos.

Dois modelos com o mesmo nome fazem o FastAPI trocar o nome dos dois por `app__<módulo>__<nome>`,
e o tipo que o front gera do OpenAPI (`components['schemas'][...]`) some sem aviso.
"""

from __future__ import annotations

from main import app

#: Repetições que já estavam no portal; nenhuma nova entra.
JA_REPETIDOS = {
    "app__esquemas__ativos__ProfundidadeSaida",
    "app__esquemas__vocabulario__ProfundidadeSaida",
}


def test_nenhum_esquema_novo_divide_o_nome_com_outro():
    nomes = set(app.openapi()["components"]["schemas"])
    assert {nome for nome in nomes if nome.startswith("app__")} <= JA_REPETIDOS
