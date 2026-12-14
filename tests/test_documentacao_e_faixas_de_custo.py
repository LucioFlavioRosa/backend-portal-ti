"""A documentação vira anexo no Blob; as faixas de custo não se sobrepõem (17/11/2026)."""

import re
from pathlib import Path

import pytest
from sqlalchemy import text

from app.banco.tabelas_ativos import Resposta
from tests.apoio_de_perguntas import POR_ID
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import _ativo, _resposta, conexao  # noqa: F401
from tests.test_conversoes_do_refinamento import _responder as _gravar
from tests.test_perguntas_restritas_e_retiradas import _perguntas, _profunda, _responder

FAIXAS = (
    "Até R$ 100 mil",
    "Acima de R$ 100 mil até R$ 500 mil",
    "Acima de R$ 500 mil até R$ 2 milhões",
    "Acima de R$ 2 milhões",
)

# -- catálogo ------------------------------------------------------------------------------


def test_documentacao_se_anexa_em_vez_de_link():
    i10 = POR_ID["i10"]
    assert i10.aceita_evidencia
    assert i10.rotulo_do_complemento is None
    assert "anex" in (i10.dica or "").lower()


def test_faixas_de_custo_nao_se_sobrepoem():
    assert POR_ID["o9"].opcoes == FAIXAS


def test_faixa_vem_antes_do_centro_de_custo(sessao):  # noqa: F811
    sql = text("select id, ordem from pergunta where id in ('o9', 'o10')")
    ordem = dict(sessao.execute(sql).all())
    assert ordem["o9"] < ordem["o10"]


# -- pela API ------------------------------------------------------------------------------


def test_documentacao_mostra_o_link_antigo_e_nao_aceita_outro(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    sessao.add(
        Resposta(
            ativo_id=a["id"],
            pergunta_id="i10",
            valor="Sim",
            complemento="https://wiki.exemplo/manual",
            origem="carga",
            versao=1,
        )
    )
    sessao.flush()
    i10 = _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())["i10"]
    assert i10["aceita_evidencia"] and i10["complemento"] == "https://wiki.exemplo/manual"
    r = _responder(cliente, csrf, a, "i10", valor="Sim", complemento="https://outro", versao=1)
    assert r.status_code == 422


def test_responder_de_novo_guarda_o_link_antigo(cliente, sessao):  # noqa: F811
    """Sem campo de link na tela, gravar o mesmo Sim não pode apagar o que já estava lá."""
    a, csrf = _profunda(cliente, sessao)
    sessao.add(
        Resposta(
            ativo_id=a["id"],
            pergunta_id="i10",
            valor="Sim",
            complemento="https://wiki.exemplo/manual",
            origem="carga",
            versao=1,
        )
    )
    sessao.flush()
    r = _responder(cliente, csrf, a, "i10", valor="Sim", versao=1)
    assert r.status_code == 200, r.text
    assert _perguntas(r.json())["i10"]["complemento"] == "https://wiki.exemplo/manual"


@pytest.mark.parametrize(
    "sai",
    [{"valor": "Não"}, {"valor": "", "nao_sei": True}, {"valor": ""}],
    ids=["nao", "nao_sei", "limpar"],
)
def test_sair_do_sim_e_voltar_guarda_o_link_antigo(cliente, sessao, sai):  # noqa: F811
    """Sem campo de link, nenhuma transição pode apagar o que já estava gravado."""
    a, csrf = _profunda(cliente, sessao)
    sessao.add(
        Resposta(
            ativo_id=a["id"],
            pergunta_id="i10",
            valor="Sim",
            complemento="https://wiki.exemplo/manual",
            origem="carga",
            versao=1,
        )
    )
    sessao.flush()
    r = _responder(cliente, csrf, a, "i10", versao=1, **sai)
    assert r.status_code == 200, r.text
    assert sessao.get(Resposta, (a["id"], "i10")).complemento == "https://wiki.exemplo/manual"
    r = _responder(cliente, csrf, a, "i10", valor="Sim", versao=2)
    assert r.status_code == 200, r.text
    assert _perguntas(r.json())["i10"]["complemento"] == "https://wiki.exemplo/manual"


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_a_faixa_nova_e_aceita(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    assert _responder(cliente, csrf, a, "o9", valor=FAIXAS[1]).status_code == 200
    antiga = _responder(cliente, csrf, a, "o9", valor="De R$ 100 mil a R$ 500 mil", versao=1)
    assert antiga.status_code == 422


# -- conversões da 0024 ----------------------------------------------------------------------

_MIGRATION_0024 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0024_documentacao_anexada_e_faixas.sql"
).read_text("utf-8")
_CONVERSAO = re.search(
    r"-- conversoes: inicio\n(.*)-- conversoes: fim", _MIGRATION_0024, re.DOTALL
).group(1)


@pytest.mark.parametrize(
    ("antes", "depois"),
    [
        ("Até R$ 100 mil", FAIXAS[0]),
        ("De R$ 100 mil a R$ 500 mil", FAIXAS[1]),
        ("De R$ 500 mil a R$ 2 milhões", FAIXAS[2]),
        ("Acima de R$ 2 milhões", FAIXAS[3]),
    ],
)
def test_faixa_antiga_vira_a_nova(conexao, antes, depois):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "o9", antes)
    conexao.exec_driver_sql(_CONVERSAO)
    versao = _resposta(conexao, a, "o9").versao
    conexao.exec_driver_sql(_CONVERSAO)  # idempotente
    assert _resposta(conexao, a, "o9").valor == depois
    assert _resposta(conexao, a, "o9").versao == versao


@pytest.mark.parametrize(
    ("antes", "depois"),
    [
        ("1 050", "1050"),
        ("1 050 usuários ativos", "1050"),
        ("12 000 usuários", "12000"),
        ("1 050 a 2 000", "1 050 a 2 000"),
        ("1050", "1050"),
    ],
)
def test_numero_de_usuarios_com_espaco_de_milhar(conexao, antes, depois):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "o5", antes)
    conexao.exec_driver_sql(_CONVERSAO)
    versao = _resposta(conexao, a, "o5").versao
    conexao.exec_driver_sql(_CONVERSAO)
    assert _resposta(conexao, a, "o5").valor == depois
    assert _resposta(conexao, a, "o5").versao == versao
