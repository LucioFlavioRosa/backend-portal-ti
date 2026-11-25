"""B2, B3 e J9: quais perguntas a ficha pede, sem banco."""

from dataclasses import replace
from itertools import product

import pytest

from app.dominio.perguntas import (
    ContextoDoAtivo,
    Dispensa,
    motivo_da_dispensa,
    natureza_casa,
    obrigatorias,
    opcionais,
    quem_responde,
    resolver,
)
from tests.apoio_de_perguntas import CATALOGO, POR_ID

NATUREZAS = (
    "produto_mercado", "modulo", "extensao", "desenvolvida", "automacao", "automacao_to",
    "dados", "componente",
)
PROFUNDIDADES = ("basica", "intermediaria", "profunda")


def contexto(natureza="produto_mercado", profundidade="profunda", **ajustes) -> ContextoDoAtivo:
    return ContextoDoAtivo(
        **{"natureza": natureza, "profundidade": profundidade, "gestao": "ti", **ajustes}
    )


def gerais(profundidade: str) -> int:
    """Perguntas sem natureza no nível da profundidade, como o cenário B2 do protótipo conta."""
    niveis = {
        "basica": (),
        "intermediaria": ("intermediaria",),
        "profunda": ("intermediaria", "profunda"),
    }
    return sum(
        1
        for p in CATALOGO
        if not p.so_para_naturezas and p.destino == "ficha" and p.nivel in niveis[profundidade]
    )


def test_j9_as_perguntas_removidas_nao_existem():
    assert len(CATALOGO) == 52  # 48 do v54, mais o9, o10, a6 e a7 (análise dos campos)
    assert not POR_ID.keys() & {"a1", "m1", "i3"}


def test_b2_contagem_de_gerais_do_refinamento():
    """Eram 13 e 32 no protótipo; o README de refinamento de campos deixa 9 e 22."""
    assert gerais("intermediaria") == 9
    assert gerais("profunda") == 22


@pytest.mark.parametrize("natureza", NATUREZAS)
def test_b2_basica_nao_exige_nada(natureza):
    assert obrigatorias(CATALOGO, contexto(natureza, "basica")) == ()


@pytest.mark.parametrize("natureza", NATUREZAS)
def test_b3_na_basica_as_tres_de_dependencia_sao_opcionais(natureza):
    # Dados e analytics dispensa a d3 (README de refinamento de campos, PR 2).
    esperadas = {"d1", "d2"} if natureza == "dados" else {"d1", "d2", "d3"}
    assert {p.id for p in opcionais(CATALOGO, contexto(natureza, "basica"))} == esperadas


@pytest.mark.parametrize("profundidade", ["intermediaria", "profunda"])
def test_fora_da_basica_nada_e_opcional(profundidade):
    assert opcionais(CATALOGO, contexto(profundidade=profundidade)) == ()


def test_profunda_inclui_tudo_da_intermediaria():
    for natureza in NATUREZAS:
        inter = {p.id for p in obrigatorias(CATALOGO, contexto(natureza, "intermediaria"))}
        prof = {p.id for p in obrigatorias(CATALOGO, contexto(natureza, "profunda"))}
        assert inter <= prof


def test_produto_de_mercado_ti_pede_todas_as_gerais():
    ids = {p.id for p in obrigatorias(CATALOGO, contexto())}
    assert len(ids) == 22


def test_o_motivo_do_seed_e_o_que_a_ficha_mostra():
    """O banco semeia o mesmo texto: a tela não pode mostrar o código."""
    assert "quem percebe a falha" in motivo_da_dispensa(POR_ID["i6"], contexto("automacao"))
    assert motivo_da_dispensa(POR_ID["i7"], contexto("automacao")) == "automação de processo"


def test_em_automacao_dez_gerais_deixam_de_valer_e_entram_as_de_robo():
    ctx = contexto("automacao")
    dispensadas = [
        p.id for p in CATALOGO if not p.so_para_naturezas and motivo_da_dispensa(p, ctx)
    ]
    assert len(dispensadas) == 10
    assert {"i6", "s7"} <= set(dispensadas)
    ids = {p.id for p in obrigatorias(CATALOGO, ctx)}
    assert not ids & set(dispensadas)
    assert {"a2", "a4", "a6", "a7"} <= ids


def test_modulo_responde_o_contrato():
    """24/11/2026: antes dispensado; agora pedido, e em branco vale o do sistema principal."""
    ctx = contexto("modulo")
    assert motivo_da_dispensa(POR_ID["o3"], ctx) is None
    assert "o3" in {p.id for p in obrigatorias(CATALOGO, ctx)}


@pytest.mark.parametrize(
    ("subtipo", "produto", "pseudo", "casa"),
    [
        ("aegea", False, "ext_aegea", True),
        ("terceiro", False, "ext_aegea", False),
        ("terceiro", False, "ext_terceiro", True),
        ("aegea", False, "produto", False),
        ("aegea", True, "produto", True),
    ],
)
def test_pseudonaturezas(subtipo, produto, pseudo, casa):
    p = next(q for q in CATALOGO if pseudo in q.so_para_naturezas)
    ctx = contexto("extensao", subtipo=subtipo, produto_digital=produto)
    assert natureza_casa(p, ctx) is casa


def test_sem_natureza_nao_casa_com_pergunta_de_natureza():
    p = next(q for q in CATALOGO if q.so_para_naturezas)
    assert natureza_casa(p, contexto(None)) is False
    geral = next(q for q in CATALOGO if not q.so_para_naturezas)
    assert natureza_casa(geral, contexto(None)) is True


def test_gestao_isolada_dispensa_e_vem_antes_da_natureza():
    p = next(q for q in CATALOGO if any(d.por == "gestao" for d in q.dispensas))
    assert motivo_da_dispensa(p, contexto(gestao="isolada")) == "ferramenta isolada do negócio"
    pela_natureza = Dispensa("natureza", "dados", "pela natureza")
    com_as_duas = replace(p, dispensas=(*p.dispensas, pela_natureza))
    assert (
        motivo_da_dispensa(com_as_duas, contexto("dados", gestao="isolada"))
        == "ferramenta isolada do negócio"
    )
    assert motivo_da_dispensa(p, contexto(gestao="ti")) is None


def test_ficha_sem_profundidade_nao_exige_nada():
    assert obrigatorias(CATALOGO, contexto(profundidade=None)) == ()
    assert opcionais(CATALOGO, contexto(profundidade=None)) == ()


def test_texto_pela_natureza_e_a_dica_da_gestao_vence_a_da_natureza():
    d1 = POR_ID["d1"]
    assert resolver(d1, contexto()).texto == d1.texto
    assert resolver(d1, contexto("dados")).texto == "De quais sistemas vêm os dados?"
    s4 = POR_ID["s4"]
    pela_gestao = next(
        v.dica for v in s4.variantes if v.por == "gestao" and v.codigo == "fornecedor"
    )
    assert resolver(s4, contexto("automacao", gestao="fornecedor")).dica == pela_gestao


def test_dica_pela_natureza():
    r = resolver(POR_ID["d2"], contexto("modulo"))
    assert "plataforma-pai" in r.dica


def test_resolver_traz_o_motivo_quando_dispensada():
    r = resolver(POR_ID["o3"], contexto("dados"))
    assert r.motivo_da_dispensa == "dados e analytics"
    assert resolver(POR_ID["o3"], contexto()).motivo_da_dispensa is None


@pytest.mark.parametrize(
    ("base", "gestao", "esperado"),
    [
        ("Responsável técnico", "ti", "Responsável técnico"),
        ("Responsável técnico", None, "Responsável técnico"),
        (
            "Responsável técnico",
            "compartilhada",
            "Responsável técnico + administrador funcional (negócio)",
        ),
        ("Responsável técnico", "isolada", "Responsável de negócio"),
        ("Responsável técnico", "fornecedor", "Responsável de negócio, com apoio do fornecedor"),
        ("Responsável técnico + responsável de negócio", "isolada", "Responsável de negócio"),
        (
            "Responsável técnico + Segurança da Informação",
            "fornecedor",
            "Responsável de negócio + Segurança da Informação, com apoio do fornecedor",
        ),
    ],
)
def test_quem_responde_muda_com_a_gestao(base, gestao, esperado):
    assert quem_responde(base, gestao) == esperado


def test_f4_i4_as_24_combinacoes_devolvem_ficha_valida():
    combinacoes = list(product(NATUREZAS, PROFUNDIDADES))
    assert len(combinacoes) == 24
    for natureza, profundidade in combinacoes:
        ctx = contexto(natureza, profundidade)
        pedidas = obrigatorias(CATALOGO, ctx)
        assert len({p.id for p in pedidas}) == len(pedidas)
        assert (profundidade == "basica") == (not pedidas)
        for p in CATALOGO:
            r = resolver(p, ctx)
            assert r.texto
        assert all(not motivo_da_dispensa(p, ctx) and natureza_casa(p, ctx) for p in pedidas)
