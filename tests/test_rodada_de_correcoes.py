"""Rodada de correções (13/12/2026): o 409 do nome repetido diz qual ativo já existe."""

# ruff: noqa: F401, F811

from app.casos_de_uso import registrar_ativo
from app.configuracao import obter_configuracao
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


def test_a_colisao_na_gravacao_tambem_diz_qual_ativo_tem_o_nome(cliente, sessao, monkeypatch):
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    existente = apoio.registrar(cliente, csrf, nome=f"Corrida {s}")
    # Os dois pedidos passam pela conferência ao mesmo tempo: só o índice único recusa.
    monkeypatch.setattr(registrar_ativo, "recusar_nome_em_uso", lambda *_: None)

    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(nome=f"corrida {s}"), headers=csrf)

    assert r.status_code == 409
    assert r.json()["ativo_existente"] == {"id": existente["id"], "nome": f"Corrida {s}"}

# -- F54: o registro sabe o limite do arquivo antes de ter o ativo --------------------------


def test_f54_o_registro_le_os_limites_do_arquivo_da_documentacao(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "owner")

    r = cliente.get("/api/registro/limites")

    assert r.status_code == 200, r.text
    configuracao = obter_configuracao()
    assert r.json() == {
        "tamanho_maximo_da_evidencia": configuracao.blob_tamanho_maximo,
        "tamanho_maximo_da_planilha": configuracao.blob_tamanho_maximo_da_planilha,
    }
