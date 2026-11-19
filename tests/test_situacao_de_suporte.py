"""§11.2 e §11.3: situação de suporte, do ativo e proposta de radar. Com relógio fixo, sem banco."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.dominio.catalogo import (
    TecnologiaDoAtivo,
    chave_normalizada,
    conferir_cadastro,
    nome_da_tecnologia,
    pior_radar,
    proibido_bloqueia,
    proposta_de_radar,
    regra_de_tecnologia,
    situacao_de_suporte,
    situacao_do_ativo,
)
from app.dominio.erros import NaoAutorizado, RegraViolada
from app.dominio.identidade import Escopo, UsuarioAtual
from app.dominio.politica import exigir_aceitar_excecao

HOJE = date(2026, 11, 6)


@pytest.mark.parametrize(
    "padrao,estendido,esperada",
    [
        (None, None, "desconhecida"),
        (None, date(2030, 1, 1), "desconhecida"),
        (date(2028, 1, 1), None, "suportado"),
        (date(2027, 11, 7), None, "suportado"),
        (date(2027, 11, 6), None, "proximo"),
        (date(2026, 11, 7), None, "proximo"),
        (date(2026, 11, 6), None, "sem"),
        (date(2026, 1, 1), date(2027, 1, 1), "estendido"),
        (date(2026, 1, 1), date(2026, 11, 6), "sem"),
        (date(2025, 1, 1), date(2026, 1, 1), "sem"),
        (date(2025, 1, 1), None, "sem"),
    ],
)
def test_situacao_de_suporte(padrao, estendido, esperada):
    assert situacao_de_suporte(padrao, estendido, HOJE) == esperada


def _t(situacao, excecao=False, radar=None):
    return TecnologiaDoAtivo(situacao=situacao, com_excecao=excecao, radar=radar)


def test_ativo_so_em_saas_ou_modulo_nao_se_aplica():
    assert situacao_do_ativo("produto_mercado", ("saas",), [_t("sem")]) == "na"
    assert situacao_do_ativo("modulo", ("azure",), [_t("sem")]) == "na"


def test_extensao_da_aegea_pede_tecnologias_p13():
    assert situacao_do_ativo("extensao", ("azure",), []) == "sem-dado"


def test_sem_tecnologia_e_sem_dado():
    assert situacao_do_ativo("produto_mercado", ("azure",), []) == "sem-dado"


def test_vale_a_pior_situacao_na_ordem_de_gravidade():
    ordem = ["suportado", "desconhecida", "proximo", "estendido", "sem"]
    for i in range(1, len(ordem)):
        lista = [_t(s) for s in ordem[: i + 1]]
        assert situacao_do_ativo("desenvolvida", ("azure",), lista) == ordem[i]


def test_excecao_tira_a_tecnologia_da_conta():
    lista = [_t("sem", excecao=True), _t("suportado")]
    assert situacao_do_ativo("desenvolvida", ("azure",), lista) == "excecao"


def test_excecao_nao_esconde_outra_tecnologia_sem_suporte():
    lista = [_t("sem", excecao=True), _t("sem")]
    assert situacao_do_ativo("desenvolvida", ("azure",), lista) == "sem"
    lista = [_t("proximo", excecao=True), _t("estendido")]
    assert situacao_do_ativo("desenvolvida", ("azure",), lista) == "estendido"


def test_tudo_com_excecao_e_excecao():
    assert situacao_do_ativo("desenvolvida", ("azure",), [_t("sem", excecao=True)]) == "excecao"


def test_pior_radar_ignora_quem_tem_excecao_e_nao_se_aplica():
    lista = [_t("sem", True, "proibido"), _t("suportado", False, "manter")]
    assert pior_radar("desenvolvida", ("azure",), lista) == "manter"
    assert pior_radar("modulo", ("azure",), [_t("sem", radar="proibido")]) is None
    assert pior_radar("desenvolvida", ("azure",), [_t("sem")]) is None


# -- proposta de radar ------------------------------------------------------------


def test_proposta_sem_suporte_e_proibido():
    assert proposta_de_radar(date(2025, 1, 1), None, HOJE) == "proibido"


def test_proposta_so_com_estendido_e_sempre_evitar():
    """Ajustes pós-teste, C2: sem o suporte padrão, nunca "Manter", perto ou longe do fim."""
    assert proposta_de_radar(date(2026, 1, 1), date(2028, 1, 1), HOJE) == "evitar"
    assert proposta_de_radar(date(2026, 1, 1), date(2029, 1, 1), HOJE) == "evitar"


@pytest.mark.parametrize(
    ("padrao", "estendido", "esperada"),
    [
        (date(2030, 1, 1), None, "adotar"),  # suportado
        (date(2027, 1, 1), None, "manter"),  # padrão perto do fim
        (date(2026, 1, 1), date(2031, 1, 1), "evitar"),  # só estendido
        (date(2025, 1, 1), date(2026, 1, 1), "proibido"),  # sem suporte nenhum
        (None, None, None),  # sem data
    ],
)
def test_matriz_da_situacao_de_suporte_e_da_proposta(padrao, estendido, esperada):
    assert proposta_de_radar(padrao, estendido, HOJE) == esperada


def test_proposta_proximo_e_manter():
    assert proposta_de_radar(date(2027, 1, 1), None, HOJE) == "manter"


def test_proposta_sem_data_nao_propoe():
    assert proposta_de_radar(None, None, HOJE) is None


def test_proposta_a_versao_mais_nova_e_adotar_e_a_antiga_manter():
    assert proposta_de_radar(date(2030, 1, 1), None, HOJE) == "adotar"
    assert proposta_de_radar(date(2030, 1, 1), None, HOJE, irmas=[date(2028, 1, 1)]) == "adotar"
    assert proposta_de_radar(date(2030, 1, 1), None, HOJE, irmas=[date(2032, 1, 1)]) == "manter"


# -- proibido em ativo novo ---------------------------------------------------------

DECIDIDO = datetime(2026, 6, 1, 12, tzinfo=UTC)


def test_proibido_bloqueia_ativo_registrado_depois_da_decisao():
    depois = datetime(2026, 7, 1, tzinfo=UTC)
    assert proibido_bloqueia("proibido", DECIDIDO, depois, com_excecao=False) is True


def test_proibido_compara_a_hora_e_nao_so_o_dia():
    mesmo_dia_depois = datetime(2026, 6, 1, 13, tzinfo=UTC)
    mesmo_dia_antes = datetime(2026, 6, 1, 11, tzinfo=UTC)
    assert proibido_bloqueia("proibido", DECIDIDO, mesmo_dia_depois, com_excecao=False) is True
    assert proibido_bloqueia("proibido", DECIDIDO, mesmo_dia_antes, com_excecao=False) is False


def test_proibido_nao_bloqueia_ativo_antigo():
    antes = datetime(2026, 5, 1, tzinfo=UTC)
    assert proibido_bloqueia("proibido", DECIDIDO, antes, com_excecao=False) is False


def test_excecao_libera():
    depois = datetime(2026, 7, 1, tzinfo=UTC)
    assert proibido_bloqueia("proibido", DECIDIDO, depois, com_excecao=True) is False


def test_proposta_nao_e_decisao_e_nao_bloqueia():
    depois = datetime(2026, 7, 1, tzinfo=UTC)
    assert proibido_bloqueia("proibido", None, depois, com_excecao=False) is False


def test_outro_radar_nao_bloqueia():
    depois = datetime(2026, 7, 1, tzinfo=UTC)
    assert proibido_bloqueia("evitar", DECIDIDO, depois, com_excecao=False) is False


# -- cadastro -------------------------------------------------------------------------


def test_chave_ignora_espaco_caixa_e_acento():
    assert chave_normalizada("  sql server ", " 2019 ") == chave_normalizada("SQL  Server", "2019")
    assert chave_normalizada("Açaí", "1") == chave_normalizada("acai", "1")


def test_chave_nao_junta_produto_e_versao_diferentes():
    assert chave_normalizada("a b", "c") != chave_normalizada("a", "b c")


def test_nome_da_tecnologia():
    assert nome_da_tecnologia("SQL Server", "2019", "Microsoft") == "SQL Server 2019 (Microsoft)"
    assert nome_da_tecnologia("SQL Server", "2019", None) == "SQL Server 2019"


@pytest.mark.parametrize(
    "ajuste,frase",
    [
        ({"produto": " "}, "Informe produto e versão."),
        ({"versao": ""}, "Informe produto e versão."),
        ({"fonte": "  "}, "Informe a fonte da data"),
        (
            {"padrao": date(2028, 1, 1), "estendido": date(2027, 1, 1)},
            "não pode terminar antes do padrão",
        ),
    ],
)
def test_e1_a_e4_validacoes(ajuste, frase):
    base = {"produto": "X", "versao": "1", "fonte": "site", "padrao": None, "estendido": None}
    with pytest.raises(RegraViolada, match=frase):
        conferir_cadastro(**{**base, **ajuste})


def test_regra_de_tecnologia_explica_por_que():
    assert regra_de_tecnologia("modulo", ("azure",)).aplica is False
    assert "sistema principal" in regra_de_tecnologia("modulo", ("azure",)).motivo
    assert regra_de_tecnologia("produto_mercado", ("saas",)).aplica is False
    assert "SaaS" in regra_de_tecnologia("produto_mercado", ("saas",)).motivo
    assert regra_de_tecnologia("extensao", ("azure",)).aplica is True
    assert "a confirmar" in regra_de_tecnologia("dados", ("confirmar",)).motivo


# -- exceção e escopo ---------------------------------------------------------------


def _quem(irrestrito=False, torres=(), **bandeiras):
    papel = SimpleNamespace(aceita_excecao=True, edita_qualquer_ficha=False, **bandeiras)
    return UsuarioAtual(
        id=uuid4(),
        nome="Pessoa de teste",
        email="teste@exemplo.invalid",
        papel=papel,
        escopo=Escopo(irrestrito=irrestrito, torres=frozenset(torres)),
    )


def test_excecao_alcanca_so_o_escopo():
    exigir_aceitar_excecao(_quem(torres=["x"]), "x")
    exigir_aceitar_excecao(_quem(irrestrito=True), None)
    with pytest.raises(NaoAutorizado):
        exigir_aceitar_excecao(_quem(torres=["x"]), "y")
    with pytest.raises(NaoAutorizado):
        exigir_aceitar_excecao(_quem(torres=["x"]), None)