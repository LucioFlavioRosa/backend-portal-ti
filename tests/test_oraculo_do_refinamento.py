"""Os casos reais do teste E2E (§10 do README de refinamento): o que cada ficha pede.

Desde a decisão do dono do produto de 11/12/2026, a ficha pede só o que o modal de registro
pergunta, igual em qualquer profundidade: d1, o2 e s4 obrigatórias; o3, i8 e i10 opcionais.
As dispensas e a herança da plataforma (`herda_de`) continuam valendo.
"""

from dataclasses import replace

import pytest

from app.dominio.perguntas import ContextoDoAtivo, obrigatorias, opcionais
from tests.apoio_de_perguntas import CATALOGO

CASOS = [
    pytest.param(
        ContextoDoAtivo(
            natureza="produto_mercado",
            profundidade="intermediaria",
            gestao="fornecedor",
            quem="fornecedor",
            hospedagens=("saas",),
        ),
        ({"d1", "o2", "s4"}, {"o3", "i8", "i10"}),
        id="A-pesquisa-de-clima",
    ),
    pytest.param(
        ContextoDoAtivo(
            natureza="modulo",
            profundidade="intermediaria",
            gestao="ti",
            criticidade="Alta",
            herda_de="ERP Exemplo",
        ),
        ({"d1", "o2", "s4"}, {"o3", "i8", "i10"}),
        id="B-contas-a-pagar",
    ),
    pytest.param(
        ContextoDoAtivo(
            natureza="extensao",
            subtipo="terceiro",
            profundidade="intermediaria",
            gestao="ti",
            criticidade="Alta",
            herda_de="ERP Exemplo",
        ),
        ({"d1", "o2", "s4"}, {"o3", "i8", "i10"}),
        id="C-captura-de-notas",
    ),
    pytest.param(
        ContextoDoAtivo(
            natureza="desenvolvida",
            profundidade="intermediaria",
            gestao="ti",
            quem="fabrica",
            hospedagens=("azure",),
        ),
        ({"d1", "o2", "s4"}, {"o3", "i8", "i10"}),
        id="D-agendamento-de-vistoria",
    ),
    pytest.param(
        ContextoDoAtivo(
            natureza="dados", profundidade="intermediaria", gestao="ti", herda_de="Power BI"
        ),
        # s4 vem do Power BI; o3 não vale para dados e analytics.
        ({"d1", "o2"}, {"i8", "i10"}),
        id="E-painel-de-inadimplencia",
    ),
    pytest.param(
        ContextoDoAtivo(
            natureza="automacao_to",
            profundidade="intermediaria",
            gestao="compartilhada",
            hospedagens=("unidades",),
            criticidade="Alta",
        ),
        ({"d1", "o2", "s4"}, {"o3", "i8", "i10"}),
        id="F-supervisorio-da-eta",
    ),
]


@pytest.mark.parametrize(("ctx", "esperadas"), CASOS)
def test_ca4_o_que_cada_caso_pede(ctx, esperadas):
    pedidas, opcionais_ = esperadas
    assert {p.id for p in obrigatorias(CATALOGO, ctx)} == pedidas
    assert {p.id for p in opcionais(CATALOGO, ctx)} == opcionais_


@pytest.mark.parametrize(("ctx", "esperadas"), CASOS)
def test_ca4_a_basica_pede_o_mesmo_que_a_intermediaria(ctx, esperadas):
    na_basica = replace(ctx, profundidade="basica")
    assert {p.id for p in obrigatorias(CATALOGO, na_basica)} == esperadas[0]
