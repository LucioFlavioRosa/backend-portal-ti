"""CA-273: o link da documentação no registro grava a versão 1, na mesma transação."""

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo, AtivoEvento, DocumentacaoVersao
from app.dominio.erros import RegraViolada
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def _registrar(cliente, csrf, i10, **ajustes):  # noqa: F811
    respostas = [{"pergunta_id": "i10", **i10}] if i10 else []
    corpo = apoio.corpo_do_registro(respostas_da_ficha=respostas, **ajustes)
    return cliente.post("/api/ativos", json=corpo, headers=csrf)


def _documentacao(ficha):
    i10 = next(p for c in ficha["camadas"] for p in c["perguntas"] if p["id"] == "i10")
    return i10["documentacao"]


def test_ca273_registro_com_sim_e_link_grava_a_versao_1(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _registrar(
        cliente, csrf, {"valor": "Sim"}, documentacao_link=" https://wiki.exemplo/manual "
    )
    assert r.status_code == 201, r.text
    doc = _documentacao(r.json())
    assert doc["atual"]["numero"] == 1
    assert doc["atual"]["tipo"] == "link"
    assert doc["atual"]["url"] == "https://wiki.exemplo/manual"
    assert doc["anteriores"] == []
    eventos = sessao.scalar(
        select(func.count())
        .select_from(AtivoEvento)
        .where(AtivoEvento.ativo_id == r.json()["id"], AtivoEvento.tipo == "documentacao")
    )
    assert eventos == 1


def test_ca273_registro_com_sim_sem_link_nao_grava_versao(cliente, sessao):  # noqa: F811
    """O arquivo sobe depois do registro, pela rota da documentação."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _registrar(cliente, csrf, {"valor": "Sim"})
    assert r.status_code == 201, r.text
    assert _documentacao(r.json()) == {"atual": None, "anteriores": []}


@pytest.mark.parametrize(
    "i10",
    [{"valor": "Não"}, {"valor": None, "nao_sei": True}, None],
    ids=["nao", "nao_sei", "sem_resposta"],
)
def test_ca273_link_sem_o_sim_da_422_e_nao_registra(cliente, sessao, i10):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = sessao.scalar(select(func.count()).select_from(Ativo))
    r = _registrar(cliente, csrf, i10, documentacao_link="https://wiki.exemplo/manual")
    assert r.status_code == 422
    assert '"Sim"' in r.json()["detalhe"]
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == antes


def test_ca273_recusa_depois_da_versao_desfaz_o_ativo_e_a_versao(
    cliente, sessao, monkeypatch  # noqa: F811
):
    from app.casos_de_uso import registrar_ativo_completo

    def recusa(*_args):
        raise RegraViolada("Recusado depois da versão 1.")

    monkeypatch.setattr(registrar_ativo_completo, "concluir_registro", recusa)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ativos = sessao.scalar(select(func.count()).select_from(Ativo))
    versoes = sessao.scalar(select(func.count()).select_from(DocumentacaoVersao))
    r = _registrar(cliente, csrf, {"valor": "Sim"}, documentacao_link="https://wiki/manual")
    assert r.status_code == 422
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == ativos
    assert sessao.scalar(select(func.count()).select_from(DocumentacaoVersao)) == versoes


@pytest.mark.parametrize(
    "link", ["wiki.exemplo/manual", "ftp://wiki/manual", "https://user:senha@wiki/manual"]
)
def test_ca273_link_invalido_da_422_e_nao_registra(cliente, sessao, link):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = sessao.scalar(select(func.count()).select_from(Ativo))
    r = _registrar(cliente, csrf, {"valor": "Sim"}, documentacao_link=link)
    assert r.status_code == 422
    assert "link da documentação" in r.json()["detalhe"]
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == antes
