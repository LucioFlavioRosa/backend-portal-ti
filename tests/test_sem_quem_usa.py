# ruff: noqa: F811  (as fixtures vêm de test_reclassificacao e reaparecem como parâmetros)
"""Quem usa (áreas) deixou de ser exigido: registrar, concluir, pedir, corrigir e aprovar
sem áreas, e nenhum desses caminhos apaga as áreas que o ativo já tem."""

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


def _areas_no_banco(sessao, a) -> set:
    return set(sessao.scalars(select(AtivoArea.area_id).where(AtivoArea.ativo_id == a["id"])))


def _sem_areas(corpo: dict) -> dict:
    corpo.pop("areas")
    return corpo


def _registrar_sem_areas(cliente, csrf, sessao, **ajustes):
    corpo = apoio.corpo_do_registro(apoio.area(sessao).id, **ajustes)
    corpo.pop("areas")
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()


def _pedir_sem_areas(cliente, csrf, a, area):
    return cliente.post(
        f"/api/ativos/{a['id']}/reclassificacoes", json=_sem_areas(_corpo(area)), headers=csrf
    )


def test_registrar_sem_areas_nao_cria_vinculo(cliente, csrf, sessao):
    a = _registrar_sem_areas(cliente, csrf, sessao, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    assert a["paisagem"]["areas"] == []
    assert _areas_no_banco(sessao, a) == set()
    linha = next(c for c in a["camada_1"] if c["chave"] == "area")
    assert linha["situacao"] == "na"


def test_aprovar_reclassificacao_de_ativo_recem_registrado_sem_areas(cliente, csrf, area, sessao):
    a = _registrar_sem_areas(cliente, csrf, sessao, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    r = _pedir_sem_areas(cliente, csrf, a, area)
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    assert sessao.get(PedidoDeReclassificacao, pid).areas == []

    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    assert _areas_no_banco(sessao, a) == set()


def test_aprovar_nao_apaga_areas_de_ativo_antigo(cliente, csrf, area, sessao):
    outra = apoio.area(sessao)
    a = apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=TRIAGEM,
        respostas_do_registro=MERCADO,
        areas=[str(area.id), str(outra.id)],
    )
    r = _pedir_sem_areas(cliente, csrf, a, area)
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]

    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == {area.id, outra.id}
    assert [x["principal"] for x in _ficha(cliente, a)["paisagem"]["areas"]].count(True) == 1


def test_concluir_sem_areas_mantem_as_existentes(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER)
    corpo = _sem_areas(_corpo(area))
    corpo.pop("justificativa")
    r = cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == {area.id}


def test_concluir_com_lista_vazia_mantem_as_existentes(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER)
    corpo = _corpo(area, areas=[])
    corpo.pop("justificativa")
    r = cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == {area.id}


def test_pedido_com_lista_vazia_guarda_e_reaplica_as_areas_de_hoje(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    r = cliente.post(
        f"/api/ativos/{a['id']}/reclassificacoes", json=_corpo(area, areas=[]), headers=csrf
    )
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    assert sessao.get(PedidoDeReclassificacao, pid).areas == [area.id]
    assert _decidir(cliente, _arquitetura(cliente, sessao), pid).status_code == 200
    assert _areas_no_banco(sessao, a) == {area.id}


def test_concluir_ativo_sem_areas(cliente, csrf, area, sessao):
    a = _registrar_sem_areas(
        cliente, csrf, sessao, triagem=TRIAGEM, respostas_do_registro=SEM_SABER
    )
    corpo = _sem_areas(_corpo(area))
    corpo.pop("justificativa")
    r = cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    assert _areas_no_banco(sessao, a) == set()


def test_correcao_pela_divergencia_em_ativo_sem_areas(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    sessao.query(AtivoArea).filter(AtivoArea.ativo_id == a["id"]).delete()
    sessao.flush()
    r = _corrigir(cliente, csrf, a, "tri0", "triagem")
    assert r.status_code == 200, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text


def test_editar_a_ficha_de_ativo_sem_areas_nao_pede_equipe(cliente, csrf, sessao):
    a = _registrar_sem_areas(cliente, csrf, sessao, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    f = _ficha(cliente, a)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": f["versao"], "criticidade": "Alta"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
