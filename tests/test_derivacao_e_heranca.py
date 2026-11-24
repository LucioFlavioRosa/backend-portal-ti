"""Derivação e herança (README de refinamento de campos, PR 3), sem banco."""

from dataclasses import replace

import pytest

from app.dominio.derivados import (
    FonteDosDerivados,
    criticidade_derivada,
    derivados,
)
from app.dominio.perguntas import (
    ContextoDoAtivo,
    herdadas,
    herdam_se_vazias,
    motivo_da_dispensa,
    obrigatorias,
)
from tests.apoio_de_perguntas import CATALOGO, POR_ID

BASE = FonteDosDerivados(
    triagem=("nao", "nao", "nao", "nao"),
    origens=("declarada",) * 4,
    gestao="ti",
    quem="fornecedor",
    hospedagens=("azure",),
    natureza="produto_mercado",
)


def valores(f: FonteDosDerivados) -> dict[str, tuple[str, str]]:
    return {k: (d.valor, d.derivada_de) for k, d in derivados(f).items()}


# -- §4.1 derivados novos ------------------------------------------------------------------


def test_so_saas_deriva_d2_s3_e_i6_pela_hospedagem():
    v = valores(replace(BASE, hospedagens=("saas",)))
    assert v["d2"] == ("Não depende de serviços de infraestrutura da Aegea", "onde_roda")
    assert v["s3"] == ("Pela internet", "onde_roda")
    assert v["i6"] == ("Responsabilidade do fornecedor (SaaS)", "onde_roda")
    assert "s2" not in v, "no SaaS, o país dos dados se pergunta"


@pytest.mark.parametrize(
    "hospedagens", [("azure",), ("onprem",), ("unidades",), ("azure", "onprem")]
)
def test_fora_do_saas_os_dados_ficam_no_brasil(hospedagens):
    assert valores(replace(BASE, hospedagens=hospedagens))["s2"] == ("Brasil", "onde_roda")


def test_hibrido_com_saas_nao_deriva_s2_nem_os_do_saas():
    v = valores(replace(BASE, hospedagens=("azure", "saas")))
    assert not v.keys() & {"s2", "d2", "i6"}
    assert "s3" not in v or v["s3"][1] == "registro"


@pytest.mark.parametrize(
    ("p3", "esperado"),
    [("sim", "Internet e rede interna"), ("nao", "Rede interna ou VPN/ZTNA")],
)
def test_s3_pela_triagem_fora_do_saas(p3, esperado):
    v = valores(replace(BASE, triagem=("nao", "nao", p3, "nao")))
    assert v["s3"] == (esperado, "registro")


def test_s3_nao_sai_da_triagem_da_carga_nem_do_nao_sei():
    da_carga = replace(BASE, triagem=("nao", "nao", "sim", "nao"), origens=("padrao",) * 4)
    assert "s3" not in valores(da_carga)
    assert "s3" not in valores(replace(BASE, triagem=("nao", "nao", "nao_sei", "nao")))


def test_o2_pela_fabrica_e_pela_equipe_interna():
    fabrica = replace(BASE, gestao="ti", quem="fabrica", natureza="desenvolvida")
    assert valores(fabrica)["o2"] == ("Fábrica de software contratada", "registro")
    interna = replace(BASE, gestao="ti", quem="ti", natureza="desenvolvida")
    assert valores(interna)["o2"] == ("Equipe interna da Aegea", "registro")
    assert "o2" not in valores(replace(interna, natureza="automacao"))


def test_o2_pela_gestao_vem_antes_de_quem_construiu():
    """Provisório (PENDENCIAS P28): a gestão já dizia quem sustenta antes do refinamento."""
    f = replace(BASE, gestao="fornecedor", quem="fabrica", natureza="desenvolvida")
    assert valores(f)["o2"] == ("Fornecedor do produto", "registro")


def test_c2_nao_e_mais_derivada():
    assert "c2" not in valores(replace(BASE, quem="ti", natureza="desenvolvida"))


# -- criticidade proposta pela triagem ----------------------------------------------------


def test_triagem_p1_sim_propoe_criticidade_alta():
    assert criticidade_derivada(("sim", "nao", "nao", "nao"), ("declarada",) * 4, None, None) == (
        "Alta",
        "derivada",
    )


def test_criticidade_de_uma_pessoa_nao_e_trocada():
    assert criticidade_derivada(
        ("sim", "nao", "nao", "nao"), ("declarada",) * 4, "Média", "Plataforma"
    ) == ("Média", "Plataforma")


def test_proposta_some_quando_a_triagem_muda():
    assert criticidade_derivada(
        ("nao", "nao", "nao", "nao"), ("declarada",) * 4, "Alta", "derivada"
    ) == (None, None)


def test_triagem_da_carga_nao_propoe_criticidade():
    assert criticidade_derivada(("sim", "nao", "nao", "nao"), ("padrao",) * 4, None, None) == (
        None,
        None,
    )


# -- §4.2 herança --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("natureza", "quem", "esperadas"),
    [
        ("modulo", None, set()),
        ("extensao", None, set()),
        ("dados", None, {"s2", "s4"}),
        ("desenvolvida", "area", {"s2", "s4"}),
        ("desenvolvida", "ti", set()),
        ("produto_mercado", None, set()),
    ],
)
def test_o_que_cada_natureza_herda(natureza, quem, esperadas):
    assert herdadas(natureza, quem) == esperadas


def test_herdada_vira_dispensa_com_o_nome_do_pai():
    ctx = ContextoDoAtivo(
        natureza="dados", profundidade="intermediaria", gestao="ti", herda_de="Power BI"
    )
    assert motivo_da_dispensa(POR_ID["s4"], ctx) == "herda de Power BI"
    assert "s4" not in {p.id for p in obrigatorias(CATALOGO, ctx)}


@pytest.mark.parametrize(
    ("natureza", "esperadas"),
    [
        (
            "modulo",
            {"o2", "o3", "o4", "o5", "o8", "o9", "o10", "i4", "i5", "i10", "i11", "i12"}
            | {"d2", "s2", "s3", "s4"},
        ),
        ("extensao", {"i4", "i5", "i11", "i12", "d2", "s2", "s3", "s4"}),
        ("dados", set()),
        ("desenvolvida", set()),
    ],
)
def test_o_que_herda_quando_fica_em_branco(natureza, esperadas):
    assert herdam_se_vazias(natureza) == esperadas


def test_no_modulo_o_que_herda_se_vazio_e_pedido_e_se_responde():
    """Decisão de 24/11/2026: o módulo pode responder; em branco, vale o do pai."""
    ctx = ContextoDoAtivo(
        natureza="modulo", profundidade="intermediaria", gestao="ti", herda_de="ERP Exemplo"
    )
    assert motivo_da_dispensa(POR_ID["s4"], ctx) is None
    assert "s4" in {p.id for p in obrigatorias(CATALOGO, ctx)}


def test_sem_pai_ou_plataforma_conhecidos_nada_e_herdado():
    ctx = ContextoDoAtivo(natureza="dados", profundidade="intermediaria", gestao="ti")
    assert motivo_da_dispensa(POR_ID["s4"], ctx) is None


# -- §4.3 triagem coerente com o registro -------------------------------------------------


def test_saas_marca_a_pergunta_3_como_derivada():
    from app.dominio.derivados import origens_da_triagem

    assert origens_da_triagem(["nao", "sim", "sim", "nao"], ["saas"]) == [
        "declarada",
        "declarada",
        "derivada",
        "declarada",
    ]


def test_quem_muda_a_pergunta_3_declara():
    from app.dominio.derivados import origens_da_triagem

    assert origens_da_triagem(["nao", "sim", "nao", "nao"], ["saas"]) == ["declarada"] * 4
    assert origens_da_triagem(["nao", "sim", "sim", "nao"], ["azure"]) == ["declarada"] * 4
