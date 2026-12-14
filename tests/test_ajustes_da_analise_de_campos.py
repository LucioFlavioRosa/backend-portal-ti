"""Ajustes da análise dos campos (simulação de jornadas sobre o protótipo v54, 17/11/2026)."""

import re
from pathlib import Path

import pytest

from app.banco.tabelas_ativos import Resposta
from app.dominio.erros import RegraViolada
from app.dominio.perguntas import ContextoDoAtivo, obrigatorias, resolver
from app.dominio.respostas import valor_da_resposta
from tests.apoio_de_perguntas import CATALOGO, POR_ID
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import _ativo, _resposta, conexao  # noqa: F401
from tests.test_conversoes_do_refinamento import _responder as _gravar
from tests.test_perguntas_restritas_e_retiradas import (
    _evidencia,
    _perguntas,
    _profunda,
    _responder,
    _responsavel_da_ficha,
)

# -- catálogo ------------------------------------------------------------------------------


def test_unidades_controladas_saem_com_a_0042():
    """A 0026 devolveu a t1 à ficha; a 0042 a retira, e a t2 guarda quem a via."""
    assert POR_ID["t1"].destino == "retirada"
    assert not POR_ID["t1"].restrita_a
    assert POR_ID["t2"].destino == "retirada"
    assert POR_ID["t2"].restrita_a


def test_custo_vira_faixa_e_centro_de_custo_separados():
    assert POR_ID["o6"].destino == "retirada"
    faixa, centro = POR_ID["o9"], POR_ID["o10"]
    assert faixa.tipo_resposta == "opcoes" and len(faixa.opcoes) >= 3
    assert centro.tipo_resposta == "texto"
    for p in (faixa, centro):
        # Retirada pela 0042; o que já foi respondido continua visível só ao superusuário.
        assert p.destino == "retirada" and set(p.restrita_a) == {"superusuario"}
        assert p.nivel == "profunda"
        # A dispensa do módulo saiu na 0035: o vazio vale o do sistema principal.
        assert not any(d.codigo == "modulo" for d in p.dispensas)


def test_quem_percebe_a_falha_vira_duas_respostas_fechadas():
    assert POR_ID["a5"].destino == "retirada"
    for pid in ("a6", "a7"):
        p = POR_ID[pid]
        assert p.tipo_resposta == "opcoes" and p.opcoes
        assert p.so_para_naturezas == ("automacao",)
        assert p.nivel == "intermediaria" and p.destino == "retirada"


def test_usuarios_e_numero():
    assert POR_ID["o5"].tipo_resposta == "numero"


# -- o que vale como número ------------------------------------------------------------------


def _numero():
    return resolver(
        POR_ID["o5"], ContextoDoAtivo(natureza="produto_mercado", profundidade="profunda")
    )


@pytest.mark.parametrize(
    ("digitado", "gravado"), [("1050", "1050"), ("1.050", "1050"), (" 1 050 ", "1050"), ("0", "0")]
)
def test_numero_aceita_separador_de_milhar(digitado, gravado):
    assert valor_da_resposta(_numero(), digitado, nao_sei=False) == gravado


@pytest.mark.parametrize("digitado", ["mil", "1,5", "-3", "1050 usuários", "1234567890"])
def test_numero_recusa_o_que_nao_e_inteiro(digitado):
    with pytest.raises(RegraViolada, match="número"):
        valor_da_resposta(_numero(), digitado, nao_sei=False)


# -- pela API ------------------------------------------------------------------------------


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_usuarios_grava_o_numero_limpo(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    r = _responder(cliente, csrf, a, "o5", valor="1.050")
    assert r.status_code == 200, r.text
    assert _perguntas(r.json())["o5"]["resposta"] == "1050"
    assert _responder(cliente, csrf, a, "o5", valor="muitos", versao=1).status_code == 422


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_faixa_de_custo_so_quem_tem_o_papel(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    faixa = POR_ID["o9"].opcoes[0]
    assert _responder(cliente, csrf, a, "o9", valor=faixa).status_code == 200
    dono = _responsavel_da_ficha(cliente, sessao, a, csrf)
    perguntas = _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())
    assert not perguntas.keys() & {"o9", "o10"}
    assert _responder(cliente, dono, a, "o10", valor="CC 4100").status_code == 403
    assert sessao.get(Resposta, (a["id"], "o10")) is None


def test_a_resposta_antiga_do_custo_fica_no_banco(cliente, sessao):  # noqa: F811
    a, _ = _profunda(cliente, sessao)
    sessao.add(
        Resposta(ativo_id=a["id"], pergunta_id="o6", valor="R$ 480 mil", origem="carga", versao=1)
    )
    sessao.flush()
    assert "o6" not in _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())
    assert sessao.get(Resposta, (a["id"], "o6")).valor == "R$ 480 mil"


def test_automacao_nao_pede_mais_quem_percebe():
    """a6 e a7 saíram com a 0042: o modal de registro não as pergunta."""
    ctx = ContextoDoAtivo(natureza="automacao", profundidade="intermediaria", gestao="ti")
    assert not {p.id for p in obrigatorias(CATALOGO, ctx)} & {"a5", "a6", "a7"}


# -- conversão das respostas antigas do número de usuários ----------------------------------

_MIGRATION_0023 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0023_ajustes_da_analise_de_campos.sql"
).read_text("utf-8")
_CONVERSAO = re.search(
    r"-- conversoes: inicio\n(.*)-- conversoes: fim", _MIGRATION_0023, re.DOTALL
).group(1)


@pytest.mark.parametrize(
    ("antes", "depois"),
    [
        ("1.050", "1050"),
        ("1.050 usuários ativos", "1050"),
        ("320 usuários", "320"),
        ("1050", "1050"),
        ("cerca de mil", "cerca de mil"),
        ("1.050 a 2.000", "1.050 a 2.000"),
    ],
)
def test_conversao_do_numero_de_usuarios(conexao, antes, depois):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "o5", antes)
    conexao.exec_driver_sql(_CONVERSAO)
    conexao.exec_driver_sql(_CONVERSAO)  # idempotente
    assert _resposta(conexao, a, "o5").valor == depois


def test_conversao_nao_mexe_no_nao_sei(conexao):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "o5", "Não sei", nao_sei=True)
    conexao.exec_driver_sql(_CONVERSAO)
    assert _resposta(conexao, a, "o5").valor == "Não sei"


# -- a pergunta retirada que era restrita continua restrita ---------------------------------


def test_o_custo_antigo_segue_escondido_no_historico(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    sessao.add(
        Resposta(ativo_id=a["id"], pergunta_id="o6", valor="R$ 480 mil", origem="carga", versao=1)
    )
    sessao.flush()
    campos = {i.get("campo") for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()}
    assert "o6" in campos, "quem tinha o papel continua vendo"
    _responsavel_da_ficha(cliente, sessao, a, csrf)
    itens = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert "o6" not in {i.get("campo") for i in itens}
    # "R$ 480": o nome do ativo tem sufixo aleatório, que às vezes contém "480".
    assert not any("R$ 480" in (i.get("valor_novo") or "") for i in itens)


def test_evidencia_do_custo_antigo_sem_o_papel_e_403(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    e = _evidencia(sessao, a, "o6")
    _responsavel_da_ficha(cliente, sessao, a, csrf)
    assert cliente.get(f"/api/ativos/{a['id']}/evidencias/{e.id}").status_code == 403

