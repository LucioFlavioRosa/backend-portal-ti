"""Ajustes pós-teste no localhost, PR B: o que a ficha pede e o que ela herda."""

import pytest

from app.dominio.perguntas import ContextoDoAtivo, motivo_da_dispensa, obrigatorias
from tests.apoio_de_perguntas import CATALOGO, POR_ID


def _supervisorio(**ajustes):
    return ContextoDoAtivo(
        natureza="automacao_to",
        profundidade="intermediaria",
        gestao="compartilhada",
        hospedagens=("unidades",),
        **ajustes,
    )


def test_b1_unidades_controladas_sao_obrigatorias_no_supervisorio():
    assert "t1" in {p.id for p in obrigatorias(CATALOGO, _supervisorio())}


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


@pytest.mark.parametrize("pid", ["s2", "s4"])
def test_b4_robo_sem_plataforma_continua_perguntando(pid):
    ctx = _robo()
    assert motivo_da_dispensa(POR_ID[pid], ctx) is None
    assert pid in {p.id for p in obrigatorias(CATALOGO, ctx)}