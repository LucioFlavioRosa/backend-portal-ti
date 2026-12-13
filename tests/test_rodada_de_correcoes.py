"""Rodada de correções (13/12/2026): o 409 do nome repetido diz qual ativo já existe."""

# ruff: noqa: F401, F811

from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao

# -- item 12: o nome repetido diz qual ativo já existe ---------------------------------


def test_nome_repetido_e_409_com_o_ativo_existente(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    existente = apoio.registrar(cliente, csrf, nome=f"Sistema de Água {s}")

    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(nome=f"  sistema   DE agua {s} "),
        headers=csrf,
    )

    assert r.status_code == 409
    assert r.json()["detalhe"].startswith("Já existe um ativo com este nome.")
    assert r.json()["ativo_existente"] == {"id": existente["id"], "nome": f"Sistema de Água {s}"}


def test_outro_conflito_nao_traz_o_ativo_existente(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = {"nome": f"Torre {apoio.sufixo()}"}
    assert cliente.post("/api/organizacao/torres", json=corpo, headers=csrf).status_code == 201

    r = cliente.post("/api/organizacao/torres", json=corpo, headers=csrf)

    assert r.status_code == 409
    assert set(r.json()) == {"detalhe", "referencia"}
