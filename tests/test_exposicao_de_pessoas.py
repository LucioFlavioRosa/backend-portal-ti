"""Pendência por torre ou N2, nunca por pessoa; e "Minhas fichas" (refinamento, PR 7)."""

# ruff: noqa: F401, F811

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao


def test_fichas_a_completar_por_torre_e_n2_sem_nome_de_pessoa(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    f = apoio.registrar(cliente, csrf, apoio.area(sessao).id, torre_id=t.id)
    a = sessao.get(Ativo, f["id"])
    a.n2_id = n2.id
    a.responsavel_tecnico_id = apoio.pessoa(sessao).id
    sessao.flush()
    itens = cliente.get("/api/inicio", params={"torre": t.id}).json()["fichas_a_completar"]
    assert [i["grupo"] for i in itens] == [f"{t.nome} · {n2.nome}"]
    assert "responsavel" not in itens[0]


def test_minhas_fichas_mostra_so_as_da_pessoa(cliente, sessao):
    eu = apoio.usuario_com_papel(sessao, "responsavel")
    minha = apoio.pessoa(sessao, usuario=eu)
    outra = apoio.pessoa(sessao)
    admin = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    tecnico = apoio.registrar(cliente, admin, area)
    negocio = apoio.registrar(cliente, admin, area)
    de_outro = apoio.registrar(cliente, admin, area)
    sessao.get(Ativo, tecnico["id"]).responsavel_tecnico_id = minha.id
    sessao.get(Ativo, negocio["id"]).responsavel_negocio_id = minha.id
    sessao.get(Ativo, de_outro["id"]).responsavel_tecnico_id = outra.id
    sessao.flush()
    apoio.entra(cliente, eu)
    r = cliente.get("/api/inicio/minhas-fichas")
    assert r.status_code == 200, r.text
    fichas = {f["id"]: f for f in r.json()["fichas"]}
    assert set(fichas) == {tecnico["id"], negocio["id"]}
    assert fichas[tecnico["id"]]["papel"] == "Responsável técnico"
    assert fichas[negocio["id"]]["papel"] == "Responsável de negócio"
    assert 0 <= fichas[tecnico["id"]]["completude"] <= 100


def test_minhas_fichas_sem_pessoa_ligada_vem_vazia(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "leitura")
    r = cliente.get("/api/inicio/minhas-fichas")
    assert r.status_code == 200
    assert r.json() == {"fichas": []}


def test_minhas_fichas_pede_sessao(cliente):
    assert cliente.get("/api/inicio/minhas-fichas").status_code == 401
