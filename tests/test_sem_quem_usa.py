# ruff: noqa: F811  (as fixtures vêm de test_reclassificacao e reaparecem como parâmetros)
"""Quem usa (áreas) saiu da API: nada recebe nem devolve áreas. Os vínculos gravados antes
(`ativo_area`) ficam no banco, e nenhum caminho os apaga."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import AtivoArea, PedidoDeReclassificacao
from tests import apoio_de_ativos as apoio
from tests.test_reclassificacao import (  # noqa: F401
    MERCADO,
    SEM_SABER,
    TRIAGEM,
    _arquitetura,
    _cache_limpo,
    _com_divergencia_de_triagem,
    _corpo,
    _corrigir,
    _decidir,
    _ficha,
    area,
    cliente,
    csrf,
    sessao,
)


def _com_area_antiga(sessao, a, area) -> None:
    """Como os ativos de antes: um vínculo de quem usa gravado no banco."""
    sessao.add(AtivoArea(ativo_id=a["id"], area_id=area.id, principal=True))
    sessao.flush()


def _areas_no_banco(sessao, a) -> set:
    """Os vinculos de quem usa do ativo, com a marca de principal."""
    linhas = sessao.execute(
        select(AtivoArea.area_id, AtivoArea.principal).where(AtivoArea.ativo_id == a["id"])
    )
    return {tuple(linha) for linha in linhas}


def test_ficha_nao_devolve_areas_nem_o_campo_quem_usa(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    _com_area_antiga(sessao, a, area)
    f = _ficha(cliente, a)
    assert "areas" not in f["paisagem"]
    assert all(c["chave"] != "area" for c in f["camada_1"])


def test_base_e_busca_nao_devolvem_area(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    _com_area_antiga(sessao, a, area)
    [linha] = [x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"]]
    assert "area" not in linha and "areas" not in linha
    busca = cliente.get("/api/busca", params={"q": area.nome}).json()
    assert a["id"] not in [x["id"] for x in busca["resultados"]]


def test_concluir_guarda_as_areas_antigas(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, triagem=TRIAGEM, respostas_do_registro=SEM_SABER)
    _com_area_antiga(sessao, a, area)
    # Um cliente antigo ainda manda outra area: ela e ignorada.
    corpo = _corpo(area) | {"areas": [str(apoio.area(sessao).id)]}
    corpo.pop("justificativa")
    r = cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == {(area.id, True)}


def test_reclassificar_e_aprovar_guarda_as_areas_antigas(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    _com_area_antiga(sessao, a, area)
    corpo = _corpo(area) | {"areas": [str(apoio.area(sessao).id)]}
    r = cliente.post(f"/api/ativos/{a['id']}/reclassificacoes", json=corpo, headers=csrf)
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    assert sessao.get(PedidoDeReclassificacao, pid).areas == []
    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == {(area.id, True)}


def test_correcao_pela_divergencia_guarda_as_areas_antigas(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    _com_area_antiga(sessao, a, area)
    r = _corrigir(cliente, csrf, a, "tri0", "triagem")
    assert r.status_code == 200, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    assert sessao.get(PedidoDeReclassificacao, pid).areas == []
    assert _areas_no_banco(sessao, a) == {(area.id, True)}
    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == {(area.id, True)}


@pytest.mark.parametrize("gravada", ["existente", "apagada"])
def test_pedido_antigo_com_areas_ainda_e_aprovado(cliente, csrf, area, sessao, gravada):
    a = apoio.registrar(cliente, csrf, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    r = cliente.post(f"/api/ativos/{a['id']}/reclassificacoes", json=_corpo(area), headers=csrf)
    pid = r.json()["reclassificacao_pendente"]["id"]
    # Pedido gravado antes desta etapa, com as áreas de então, que podem nem existir mais.
    antiga = area.id if gravada == "existente" else uuid4()
    sessao.get(PedidoDeReclassificacao, pid).areas = [antiga]
    sessao.flush()
    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == set()
