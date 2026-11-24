"""Seção 10 do README de refinamento de campos: as obrigatórias esperadas na Intermediária.

Os casos reais do teste E2E. Obrigatória é o que a pessoa responde mais o que vem derivado;
o herdado da plataforma (`herda_de`, PR 3) sai. No módulo e na extensão, o que herda quando
fica em branco é pedido (24/11/2026): a resposta do pai é que tira a pendência, na ficha.
"""

import pytest

from app.dominio.perguntas import ContextoDoAtivo, obrigatorias
from tests.apoio_de_perguntas import CATALOGO

#: Nenhum caso pede estas na Intermediária (§10, última frase antes da Básica).
FORA_DA_INTERMEDIARIA = {"o1", "i2", "i10", "p1", "b1", "t2", "e2", "c2"}

CASOS = [
    pytest.param(
        ContextoDoAtivo(
            natureza="produto_mercado",
            profundidade="intermediaria",
            gestao="fornecedor",
            quem="fornecedor",
            hospedagens=("saas",),
        ),
        {"d1", "d3", "o3", "s1", "s2", "s4", "o2", "i11", "s3"},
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
        {"d1", "d3", "m2", "s1", "i8"} | {"o2", "o3", "i11", "i5", "s2", "s3", "s4"},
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
        {"d1", "d3", "o2", "o3", "e1", "i8", "s1"} | {"i11", "i5", "s2", "s3", "s4"},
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
        {"d1", "d3", "o3", "i11", "s1", "s4", "c1", "o2", "s2", "s3"},
        id="D-agendamento-de-vistoria",
    ),
    pytest.param(
        ContextoDoAtivo(
            natureza="dados", profundidade="intermediaria", gestao="ti", herda_de="Power BI"
        ),
        {"d1", "s1", "o2", "s3"},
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
        # A t1 voltou a ser pedida na Intermediária (ajustes pós-teste, B1).
        {"d1", "d3", "t1", "o3", "i11", "s4", "i5", "i8", "o2", "s1", "s3"},
        id="F-supervisorio-da-eta",
    ),
]


@pytest.mark.parametrize(("ctx", "esperadas"), CASOS)
def test_obrigatorias_do_oraculo(ctx, esperadas):
    assert {p.id for p in obrigatorias(CATALOGO, ctx)} == esperadas


@pytest.mark.parametrize(("ctx", "esperadas"), [pytest.param(*c.values) for c in CASOS])
def test_nada_fora_da_intermediaria_vira_pendencia(ctx, esperadas):
    assert not {p.id for p in obrigatorias(CATALOGO, ctx)} & FORA_DA_INTERMEDIARIA


@pytest.mark.parametrize(
    "natureza", ["produto_mercado", "modulo", "desenvolvida", "dados", "automacao_to"]
)
def test_na_basica_nenhuma_pergunta_e_obrigatoria(natureza):
    ctx = ContextoDoAtivo(natureza=natureza, profundidade="basica", gestao="ti", criticidade="Alta")
    assert obrigatorias(CATALOGO, ctx) == ()
