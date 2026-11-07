"""H5: o mapa, no banco vazio. Os 8 blocos e as 103 funções só existem depois da carga."""

# ruff: noqa: F401, F811

from tests.test_uma_base_so import (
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


def test_mapa_com_impacto_diz_o_estado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    f = _com_funcao(cliente, csrf, a, sessao)
    d = cliente.get("/api/capabilities", params={"impacto": a["id"]}).json()
    no = next(x for b in d["blocos"] for g in b["grupos"] for x in g["funcoes"] if x["id"] == f)
    assert no["estado"] == "para"
