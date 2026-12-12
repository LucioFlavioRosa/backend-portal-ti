"""Ajustes pós-teste no localhost, PR B: o que a ficha pede e o que ela herda."""

from pathlib import Path

import pytest
from sqlalchemy import text

from app.banco.tabelas_ativos import Dependencia, Resposta
from app.casos_de_uso.ler_ficha import FONTE_DA_FERRAMENTA_DO_REGISTRO
from app.dominio.perguntas import ContextoDoAtivo, motivo_da_dispensa, obrigatorias
from tests import apoio_de_ativos as apoio
from tests.apoio_de_perguntas import CATALOGO, POR_ID
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import _ativo, _resposta, conexao  # noqa: F401
from tests.test_conversoes_do_refinamento import _responder as _gravar

_MIGRATION_0026 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0026_unidades_controladas_voltam_para_a_ficha.sql"
).read_text("utf-8")

def _supervisorio(**ajustes):
    return ContextoDoAtivo(
        natureza="automacao_to",
        profundidade="intermediaria",
        gestao="compartilhada",
        hospedagens=("unidades",),
        **ajustes,
    )


def test_b1_unidades_controladas_sairam_com_a_0042():
    """A 0026 as tornou obrigatórias no supervisório; a 0042 as retira: o modal não pergunta."""
    assert "t1" not in {p.id for p in obrigatorias(CATALOGO, _supervisorio())}


def test_b1_a_t2_continua_fora_de_quem_preenche():
    assert "t2" not in {p.id for p in obrigatorias(CATALOGO, _supervisorio(criticidade="Alta"))}


def _robo(herda_de=None):
    return ContextoDoAtivo(
        natureza="automacao",
        profundidade="intermediaria",
        gestao="ti",
        quem="area",
        herda_de=herda_de,
    )


@pytest.mark.parametrize("pid", ["s2", "s4"])
def test_b4_robo_com_plataforma_herda_pais_e_login(pid):
    ctx = _robo("Microsoft Power Platform")
    assert motivo_da_dispensa(POR_ID[pid], ctx) == "herda de Microsoft Power Platform"
    assert pid not in {p.id for p in obrigatorias(CATALOGO, ctx)}


# A s2 saiu com a 0042; o login (s4) é do registro.
@pytest.mark.parametrize("pid", ["s4"])
def test_b4_robo_sem_plataforma_continua_perguntando(pid):
    ctx = _robo()
    assert motivo_da_dispensa(POR_ID[pid], ctx) is None
    assert pid in {p.id for p in obrigatorias(CATALOGO, ctx)}

def test_b1_a_0026_e_idempotente_e_guarda_a_resposta_antiga(conexao):  # noqa: F811
    """Revisão do Codex: quem respondeu a t1 enquanto era restrita continua com a resposta."""
    a = _ativo(conexao)
    _gravar(conexao, a, "t1", "ETA Central e 12 elevatórias")
    conexao.exec_driver_sql(_MIGRATION_0026)
    conexao.exec_driver_sql(_MIGRATION_0026)
    destino, restrita_a = conexao.execute(
        text("select destino, restrita_a from pergunta where id = 't1'")
    ).one()
    assert (destino, restrita_a) == ("ficha", None)
    r = _resposta(conexao, a, "t1")
    assert (r.valor, r.versao) == ("ETA Central e 12 elevatórias", 1)


def _perguntas(ficha):
    return {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}


def test_b4_robo_que_ja_respondeu_e_ganha_plataforma(cliente, sessao):  # noqa: F811
    """Revisão do Codex: a resposta do robô fica gravada; a ficha mostra a da plataforma."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    plataforma = apoio.registrar(cliente, csrf, area, hospedagens=["saas"])
    robo = apoio.registrar(
        cliente,
        csrf,
        area,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "a", "quem": "area"},
        produto={},
        hospedagens=["onprem"],
    )
    sessao.add(
        Resposta(
            ativo_id=robo["id"],
            pergunta_id="s4",
            valor="Senha própria do sistema",
            origem="declarada",
            versao=1,
        )
    )
    sessao.flush()
    antes = _perguntas(cliente.get(f"/api/ativos/{robo['id']}").json())["s4"]
    assert antes["resposta"] == "Senha própria do sistema" and not antes.get("herdada_de_id")

    sessao.add(
        Dependencia(
            origem_id=plataforma["id"],
            destino_id=robo["id"],
            tipo="infra",
            situacao="ativa",
            fonte=FONTE_DA_FERRAMENTA_DO_REGISTRO,
            declarada_no_ativo=robo["id"],
        )
    )
    sessao.flush()
    depois = _perguntas(cliente.get(f"/api/ativos/{robo['id']}").json())["s4"]
    assert depois["herdada_de_id"] == plataforma["id"]
    assert depois["resposta"] is None  # a plataforma ainda não respondeu
    assert sessao.get(Resposta, (robo["id"], "s4")).valor == "Senha própria do sistema"