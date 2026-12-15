"""H5: o mapa, no banco vazio. Os 8 blocos e as 103 funções só existem depois da carga."""

# ruff: noqa: F401, F811

import pytest

from tests import apoio_de_ativos as apoio
from tests.test_uma_base_so import (
    MERCADO,
    TRIAGEM,
    _ativo,
    _cache_limpo,
    _com_funcao,
    area,
    cliente,
    csrf,
    sessao,
)


def test_h5_mapa_conta_blocos_grupos_e_ativos(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    f = _com_funcao(cliente, csrf, a, sessao)
    d = cliente.get("/api/capabilities").json()
    assert d["blocos"]
    no = next(x for b in d["blocos"] for g in b["grupos"] for x in g["funcoes"] if x["id"] == f)
    assert no["ativos"] == [a["id"]]
    assert no["n_ativos"] == 1
    assert d["total_funcoes"] == sum(len(g["funcoes"]) for b in d["blocos"] for g in b["grupos"])
    assert d["funcoes_sem_sistema"] == d["total_funcoes"] - 1
    assert d["total_vinculos"] == 1


def _no_mapa(cliente, funcao_id):
    d = cliente.get("/api/capabilities").json()
    return next(
        x for b in d["blocos"] for g in b["grupos"] for x in g["funcoes"] if x["id"] == funcao_id
    )


def test_a_funcao_escolhida_no_registro_poe_o_ativo_no_mapa(cliente, csrf, area):
    """Estratégia e Planejamento › Novos Negócios (P001), sem passar pela ficha."""
    a = _ativo(cliente, csrf, area, funcoes=["P001", "P007"])
    assert a["id"] in _no_mapa(cliente, "P001")["ativos"]
    assert a["id"] in _no_mapa(cliente, "P007")["ativos"]
    camada_1 = {c["chave"]: c for c in a["camada_1"]}
    assert camada_1["funcoes"]["situacao"] == "ok"


@pytest.mark.parametrize("sem_funcao", ["vazia", "ausente"])
def test_registro_sem_funcao_e_recusado(cliente, csrf, area, sem_funcao):
    corpo = apoio.corpo_do_registro(area.id, respostas_do_registro=MERCADO, triagem=TRIAGEM)
    if sem_funcao == "vazia":
        corpo["funcoes"] = []
    else:
        del corpo["funcoes"]
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 422
    # FN-1: o registro oferece o "Não sei" na falta (CA-302).
    assert r.json()["detalhe"] == (
        "Escolha ao menos uma função de negócio no Mapa de Capabilities ou marque Não sei."
    )


def test_componente_registra_sem_funcao(cliente, csrf, area):
    componente = {"campo": "nao", "dentro": "nao", "uso": "b"}
    a = _ativo(cliente, csrf, area, respostas_do_registro=componente, funcoes=[])
    assert a["classificacao"]["natureza"] == "componente"
    camada_1 = {c["chave"]: c for c in a["camada_1"]}
    assert camada_1["funcoes"]["situacao"] == "na"


def test_funcao_que_nao_e_do_mapa_recusa_o_registro(cliente, csrf, area):
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            area.id, respostas_do_registro=MERCADO, triagem=TRIAGEM, funcoes=["P999"]
        ),
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha funções de negócio do Mapa de Capabilities."


def test_mapa_com_impacto_diz_o_estado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    f = _com_funcao(cliente, csrf, a, sessao)
    d = cliente.get("/api/capabilities", params={"impacto": a["id"]}).json()
    no = next(x for b in d["blocos"] for g in b["grupos"] for x in g["funcoes"] if x["id"] == f)
    assert no["estado"] == "para"
