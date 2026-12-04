"""Tamanho máximo dos textos do ativo e do acesso: as duas etapas do registro e a P78."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.configuracao import obter_configuracao
from app.dominio.limites_de_entrada import CMDB_MAXIMO, DESCRICAO_MAXIMA, TORRES_DE_ACESSO_MAXIMO
from app.dominio.nome_do_ativo import NOME_MAXIMO
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)


@pytest.fixture
def sessao():
    conexao = _engine.connect()
    transacao = conexao.begin()
    s = Session(bind=conexao, expire_on_commit=False)
    try:
        yield s
    finally:
        s.close()
        transacao.rollback()
        conexao.close()


@pytest.fixture
def cliente(sessao):
    limpar_todos()
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = configuracao_real
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        limpar_todos()


def _paisagem(cliente, csrf, ficha, **campos):
    return cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], **campos},
        headers=csrf,
    )


def test_identificacao_e_registro_recusam_o_mesmo_nome_longo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    longo = "x" * (NOME_MAXIMO + 1)

    etapa_1 = cliente.post(
        "/api/registro/identificacao",
        json={"nome": "x" * 20_000, "descricao": "Faz o trabalho"},
        headers=csrf,
    )
    etapa_2 = cliente.post("/api/ativos", json=apoio.corpo_do_registro(nome=longo), headers=csrf)

    assert etapa_1.status_code == etapa_2.status_code == 422
    assert etapa_1.json()["detalhe"] == etapa_2.json()["detalhe"]
    assert str(NOME_MAXIMO) in etapa_1.json()["detalhe"]


def test_identificacao_e_registro_recusam_a_mesma_descricao_longa(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    longa = "y" * (DESCRICAO_MAXIMA + 1)

    etapa_1 = cliente.post(
        "/api/registro/identificacao",
        json={"nome": f"Sistema {apoio.sufixo()}", "descricao": longa},
        headers=csrf,
    )
    etapa_2 = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(descricao=longa), headers=csrf
    )

    assert etapa_1.status_code == etapa_2.status_code == 422
    assert etapa_1.json()["detalhe"] == etapa_2.json()["detalhe"]


def test_p78_limites_provisorios_de_descricao_e_cmdb(cliente, sessao):
    """P78: descrição até 4000 e código na CMDB até 200, só para o valor novo."""
    assert (DESCRICAO_MAXIMA, CMDB_MAXIMO, TORRES_DE_ACESSO_MAXIMO) == (4000, 200, 50)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    assert _paisagem(cliente, csrf, ficha, descricao="d" * 4001).status_code == 422
    assert _paisagem(cliente, csrf, ficha, cmdb_codigo="A" * 201).status_code == 422
    aceita = _paisagem(cliente, csrf, ficha, descricao="d" * 4000, cmdb_codigo="A" * 200)
    assert aceita.status_code == 200, aceita.text


def test_p78_descricao_antiga_maior_que_o_limite_nao_trava_a_edicao(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    antiga = "d" * (DESCRICAO_MAXIMA + 500)
    sessao.execute(
        text("update ativo set descricao = :d where id = :id"), {"d": antiga, "id": ficha["id"]}
    )
    atual = cliente.get(f"/api/ativos/{ficha['id']}").json()

    # O formulário manda a descrição de volta, igual, junto com o campo alterado.
    resposta = _paisagem(cliente, csrf, atual, descricao=antiga, cmdb_codigo="CMDB-1")

    assert resposta.status_code == 200, resposta.text


def test_p78_concessao_com_torres_demais_e_recusada(cliente, sessao):
    admin = apoio.usuario_com_papel(sessao, "superusuario")
    alvo = apoio.usuario_com_papel(sessao, None)
    csrf = apoio.entra(cliente, admin)

    resposta = cliente.put(
        f"/api/acessos/{alvo.id}",
        json={
            "papel": "comum",
            "acesso_irrestrito": True,
            "torres": [f"t{i}" for i in range(TORRES_DE_ACESSO_MAXIMO + 1)],
            "versao_vista": None,
        },
        headers=csrf,
    )

    assert resposta.status_code == 422
    assert str(TORRES_DE_ACESSO_MAXIMO) in resposta.json()["detalhe"]
