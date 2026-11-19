"""Interdependências: a tela inicial com os sistemas mais conectados (daily de 19/11/2026)."""

# ruff: noqa: F401, F811

from uuid import UUID

from app.banco.tabelas_ativos import Ativo, Dependencia
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao


def _ligar(sessao, origem, destino, *, a_confirmar=False):
    sessao.add(
        Dependencia(
            origem_id=UUID(origem["id"]),
            destino_id=UUID(destino["id"]),
            tipo="dados",
            # A sugestão "a confirmar" só vem da varredura (constraint da 0031).
            fonte="varredura:databricks" if a_confirmar else "ficha",
            declarada_no_ativo=UUID(origem["id"]),
            a_confirmar=a_confirmar,
        )
    )
    sessao.flush()


def _lista(cliente, **params):
    params.setdefault("limite", 50)
    r = cliente.get("/api/dependencias/mais-conectadas", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_conta_as_duas_pontas_e_separa_o_a_confirmar(cliente, csrf, area, sessao):
    a, b, c = (_ativo(cliente, csrf, area) for _ in range(3))
    _ligar(sessao, a, b)
    _ligar(sessao, c, a)
    _ligar(sessao, a, c, a_confirmar=True)
    por_id = {x["id"]: x for x in _lista(cliente)}
    # a: origem de 2 e destino de 1; b: destino de 1; c: origem de 1 e destino de 1.
    assert (por_id[a["id"]]["conexoes"], por_id[a["id"]]["a_confirmar"]) == (3, 1)
    assert (por_id[b["id"]]["conexoes"], por_id[b["id"]]["a_confirmar"]) == (1, 0)
    assert (por_id[c["id"]]["conexoes"], por_id[c["id"]]["a_confirmar"]) == (2, 1)
    assert por_id[a["id"]]["nome"] == a["nome"]


def test_ordena_por_conexoes_e_respeita_o_limite(cliente, csrf, area, sessao):
    a, b, c = (_ativo(cliente, csrf, area) for _ in range(3))
    _ligar(sessao, a, b)
    _ligar(sessao, a, c)
    lista = _lista(cliente)
    conexoes = [x["conexoes"] for x in lista]
    assert conexoes == sorted(conexoes, reverse=True)
    assert [x["id"] for x in lista].index(a["id"]) < [x["id"] for x in lista].index(b["id"])
    assert len(_lista(cliente, limite=1)) == 1


def test_sem_limite_sao_12(cliente, csrf, area, sessao):
    # 13 sistemas ligados em fila: há mais de 12 com conexão, e a resposta corta em 12.
    fila = [_ativo(cliente, csrf, area) for _ in range(13)]
    for origem, destino in zip(fila, fila[1:], strict=False):
        _ligar(sessao, origem, destino)
    r = cliente.get("/api/dependencias/mais-conectadas")
    assert r.status_code == 200, r.text
    assert len(r.json()) == 12
    assert cliente.get("/api/dependencias/mais-conectadas", params={"limite": 0}).status_code == 422


def test_respeita_o_filtro_de_status(cliente, csrf, area, sessao):
    a, b = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    _ligar(sessao, a, b)
    sessao.get(Ativo, UUID(b["id"])).situacao = "desativado"
    sessao.flush()
    ativos = {x["id"] for x in _lista(cliente)}
    assert a["id"] in ativos and b["id"] not in ativos
    inativos = {x["id"] for x in _lista(cliente, situacao="desativado")}
    assert b["id"] in inativos and a["id"] not in inativos


def test_sem_dependencia_o_ativo_nao_aparece(cliente, csrf, area):
    solto = _ativo(cliente, csrf, area)
    assert solto["id"] not in {x["id"] for x in _lista(cliente)}


def test_quem_nao_le_o_inventario_nao_ve(cliente, sessao):
    apoio.entra(cliente, apoio.usuario_com_papel(sessao, None))
    assert cliente.get("/api/dependencias/mais-conectadas").status_code == 403
