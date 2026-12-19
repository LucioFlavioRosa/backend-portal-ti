"""§8: as divergências, sem banco."""

import pytest

from app.dominio.divergencias import FatosDaFicha, abertas, divergencias

ROTULOS = {"ti": "Gerida pela TI", "fornecedor": "Com fornecedor", "isolada": "Isolada"}


def _ids(**f):
    return [d.id for d in divergencias(FatosDaFicha(**f))]


def _sim_nao(i, valor):
    t = ["nao_sei"] * 4
    t[i] = valor
    return t


# -- triagem × evidência ---------------------------------------------------------


@pytest.mark.parametrize(
    "fatos,resposta,diverge",
    [
        ({"criticidade": "Alta"}, "nao", True),
        ({"criticidade": "Crítica"}, "nao", True),
        ({"criticidade": "Alta"}, "sim", False),
        ({"horas_da_tolerancia": 4, "tolerancia": "Até 4 horas"}, "nao", True),
        ({"horas_da_tolerancia": 24, "tolerancia": "Até 1 dia"}, "nao", False),
        ({"criticidade": "Baixa"}, "sim", True),
        ({"criticidade": "Baixa"}, "nao", False),
        ({"criticidade": "Média"}, "sim", False),
        ({"criticidade": "Alta"}, "nao_sei", False),
    ],
)
def test_pergunta_1(fatos, resposta, diverge):
    assert ("tri0" in _ids(triagem=_sim_nao(0, resposta), **fatos)) is diverge


@pytest.mark.parametrize(
    "s1,resposta,diverge",
    [
        ("Sim, dado pessoal", "nao", True),
        ("Sim, inclusive dado sensível", "nao", True),
        ("Não", "sim", True),
        ("Não", "nao", False),
        # Começa com "Não" e não é evidência.
        ("Não sei", "sim", False),
        (None, "sim", False),
    ],
)
def test_pergunta_2(s1, resposta, diverge):
    assert ("tri1" in _ids(triagem=_sim_nao(1, resposta), s1=s1)) is diverge


@pytest.mark.parametrize(
    "fatos,diverge",
    [
        ({"s3": "Pela internet"}, True),
        ({"s3": "Internet e rede interna"}, True),
        ({"s3": "Só pela rede interna"}, False),
        ({"gestao": "fornecedor", "gestao_confirmada": True}, True),
        ({"gestao": "fornecedor", "gestao_confirmada": False}, False),
        ({"hospedagens": ["saas"], "hospedagem_confirmada": True}, True),
        ({"hospedagens": ["saas"], "hospedagem_confirmada": False}, False),
        ({"o2": "Fornecedor do produto"}, True),
        ({"o2": "AMS (sustentação terceirizada)"}, True),
        ({"o2": "Equipe interna da Aegea"}, False),
        ({"o2": "Não sei"}, False),
    ],
)
def test_pergunta_3(fatos, diverge):
    assert ("tri2" in _ids(triagem=_sim_nao(2, "nao"), **fatos)) is diverge


def test_pergunta_3_sim_nao_diverge_e_nao_ha_evidencia_de_nao():
    assert "tri2" not in _ids(triagem=_sim_nao(2, "sim"), s3="Só pela rede interna")


@pytest.mark.parametrize("n,diverge", [(4, False), (5, True), (9, True)])
def test_pergunta_4(n, diverge):
    assert ("tri3" in _ids(triagem=_sim_nao(3, "nao"), sistemas_que_trocam_dados=n)) is diverge


def test_correcao_da_pergunta_1_com_base_na_criticidade():
    [d] = divergencias(FatosDaFicha(triagem=_sim_nao(0, "nao"), criticidade="Alta"))
    assert [(o.tipo, o.patch) for o in d.opcoes] == [
        ("triagem", {"pergunta": 0, "valor": "sim"}),
        ("campo", {"criticidade": "Média"}),
    ]


def test_correcao_da_pergunta_1_com_base_na_tolerancia_so_muda_a_triagem():
    [d] = divergencias(
        FatosDaFicha(triagem=_sim_nao(0, "nao"), horas_da_tolerancia=1, tolerancia="Até 1 hora")
    )
    assert [o.tipo for o in d.opcoes] == ["triagem"]


@pytest.mark.parametrize(
    "i,resposta,fatos,valor,rotulo",
    [
        (1, "nao", {"s1": "Sim, dado pessoal"}, "sim", "Sim"),
        (1, "sim", {"s1": "Não"}, "nao", "Não"),
        (2, "nao", {"s3": "Pela internet"}, "sim", "Sim"),
        (3, "nao", {"sistemas_que_trocam_dados": 5}, "sim", "Sim"),
    ],
)
def test_ca447_a_correcao_de_cada_pergunta_muda_so_aquela_resposta(
    i, resposta, fatos, valor, rotulo
):
    [d] = divergencias(FatosDaFicha(triagem=_sim_nao(i, resposta), **fatos))
    triagem = d.opcoes[0]
    assert (triagem.tipo, dict(triagem.patch)) == ("triagem", {"pergunta": i, "valor": valor})
    assert triagem.rotulo == f"Mudar a resposta da pergunta {i + 1} da triagem para {rotulo}"


def test_sem_triagem_nao_ha_divergencia_de_triagem():
    assert _ids(criticidade="Alta") == []


# -- criticidade × tolerância -----------------------------------------------------


@pytest.mark.parametrize(
    "faixa,horas,diverge",
    [
        (0, 4, False),
        (0, 24, True),
        (0, 48, True),
        (1, 24, False),
        (1, 4, True),
        # A exceção da regra: Média com mais de 24 h.
        (1, 48, False),
        (2, 48, False),
        (2, 24, True),
        (2, 4, True),
        (None, 4, False),
        (0, None, False),
    ],
)
def test_criticidade_e_tolerancia(faixa, horas, diverge):
    assert ("crit-tol" in _ids(faixa_da_criticidade=faixa, horas_da_tolerancia=horas)) is diverge


def test_criticidade_e_tolerancia_propoe_as_duas_correcoes():
    [d] = divergencias(
        FatosDaFicha(
            criticidade="Alta",
            faixa_da_criticidade=0,
            tolerancia="Até 3 dias",
            horas_da_tolerancia=72,
        )
    )
    assert [o.patch for o in d.opcoes] == [
        {"criticidade": "Baixa"},
        {"tolerancia": "Até 4 horas"},
    ]
    assert d.assinatura == "Alta|Até 3 dias"


# -- gestão × quem sustenta -------------------------------------------------------


@pytest.mark.parametrize(
    "gestao,o2,diverge",
    [
        ("ti", "A própria área de negócio", True),
        ("ti", "Equipe interna da Aegea", False),
        ("fornecedor", "Equipe interna da Aegea", True),
        ("fornecedor", "AMS (sustentação terceirizada)", True),
        ("fornecedor", "Fornecedor do produto", False),
        ("isolada", "AMS (sustentação terceirizada)", True),
        ("isolada", "Fornecedor do produto", True),
        ("isolada", "Misto: interna + terceiros", True),
        ("isolada", "A própria área de negócio", False),
        ("compartilhada", "Fornecedor do produto", False),
    ],
)
def test_gestao_e_quem_sustenta(gestao, o2, diverge):
    ids = _ids(gestao=gestao, gestao_confirmada=True, o2=o2, rotulos_de_gestao=ROTULOS)
    assert ("gest-o2" in ids) is diverge


def test_gestao_sem_confirmar_nao_diverge():
    assert "gest-o2" not in _ids(gestao="ti", o2="A própria área de negócio")


def test_ca447_gestao_corrige_a_resposta_ou_a_gestao_direto():
    [d] = divergencias(
        FatosDaFicha(
            gestao="ti",
            gestao_confirmada=True,
            o2="A própria área de negócio",
            rotulos_de_gestao=ROTULOS,
        )
    )
    assert [(o.tipo, o.patch) for o in d.opcoes] == [
        ("resposta", {"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}),
        ("gestao", {"modelo_gestao": "isolada"}),
    ]


# -- resolução ---------------------------------------------------------------------


def test_resolvida_vale_so_para_a_assinatura():
    fatos = FatosDaFicha(
        criticidade="Alta",
        faixa_da_criticidade=0,
        tolerancia="Até 1 semana",
        horas_da_tolerancia=168,
    )
    lista = divergencias(fatos)
    assert abertas(lista, {("crit-tol", "Alta|Até 1 semana")}) == []
    assert abertas(lista, {("crit-tol", "Alta|Mais de 1 semana")}) == lista
