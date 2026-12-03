"""O catálogo de perguntas refinado (README de refinamento de campos, PR 2), sem banco."""

import pytest

from app.dominio.perguntas import (
    ContextoDoAtivo,
    Dispensa,
    Pergunta,
    motivo_da_dispensa,
    obrigatorias,
    opcionais,
    pode_ver,
)
from tests.apoio_de_perguntas import CATALOGO, POR_ID

RETIRADAS = {"o7", "i2", "i12", "i7", "s5", "b1", "c2", "e2", "o6", "a5"}
RESTRITAS = {"d4", "o9", "o10", "s6", "s8", "t2", "c3", "e3", "i9"}


def contexto(
    natureza="produto_mercado", profundidade="intermediaria", **ajustes
) -> ContextoDoAtivo:
    return ContextoDoAtivo(
        **{"natureza": natureza, "profundidade": profundidade, "gestao": "ti", **ajustes}
    )


def ids(perguntas) -> set[str]:
    return {p.id for p in perguntas}


def test_os_destinos_sao_os_da_tabela():
    assert {p.id for p in CATALOGO if p.destino == "retirada"} == RETIRADAS
    assert {p.id for p in CATALOGO if p.destino == "restrita"} == RESTRITAS


def test_intermediaria_tem_9_gerais_e_profunda_22():
    """§1 do README: a Profunda fica com 22 perguntas nas Camadas 2 a 5."""
    gerais = [p for p in CATALOGO if not p.so_para_naturezas and p.destino == "ficha"]
    assert sum(1 for p in gerais if p.nivel == "intermediaria") == 9
    assert len(gerais) == 22
    assert len(obrigatorias(CATALOGO, contexto(profundidade="profunda"))) == 22


@pytest.mark.parametrize("natureza", ["produto_mercado", "automacao_to", "dados", "extensao"])
def test_retirada_e_restrita_nunca_sao_obrigatorias_nem_opcionais(natureza):
    for profundidade in ("basica", "intermediaria", "profunda"):
        ctx = contexto(natureza, profundidade, subtipo="terceiro")
        pedidas = ids(obrigatorias(CATALOGO, ctx)) | ids(opcionais(CATALOGO, ctx))
        assert not pedidas & (RETIRADAS | RESTRITAS)


def test_so_o_superusuario_ve_a_restrita():
    assert pode_ver(POR_ID["d4"], "superusuario") and pode_ver(POR_ID["i9"], "superusuario")
    assert not pode_ver(POR_ID["d4"], "comum")
    assert not pode_ver(POR_ID["i9"], "comum")
    assert not pode_ver(POR_ID["d4"], None)
    # Os códigos antigos não abrem mais nada.
    assert not pode_ver(POR_ID["d4"], "arquitetura") and not pode_ver(POR_ID["i9"], "plataforma")
    assert pode_ver(POR_ID["d1"], None)
    assert not pode_ver(POR_ID["c2"], "superusuario"), "retirada não aparece para ninguém"


@pytest.mark.parametrize("quem", ["ti", "area", "livre"])
def test_o3_e_o8_dispensadas_por_quem_construiu(quem):
    ctx = contexto(profundidade="profunda", quem=quem)
    assert motivo_da_dispensa(POR_ID["o3"], ctx)
    assert motivo_da_dispensa(POR_ID["o8"], ctx)
    assert not ids(obrigatorias(CATALOGO, ctx)) & {"o3", "o8"}


@pytest.mark.parametrize("quem", ["fornecedor", "fabrica", None])
def test_fornecedor_e_fabrica_continuam_respondendo_contrato(quem):
    ctx = contexto(profundidade="profunda", quem=quem)
    assert {"o3", "o8"} <= ids(obrigatorias(CATALOGO, ctx))


def test_a_dispensa_segue_a_ordem_gestao_natureza_quem_hospedagem():
    p = Pergunta(
        id="x",
        camada=3,
        secao="donos",
        texto="Pergunta",
        nivel="intermediaria",
        dispensas=(
            Dispensa("hospedagem", "saas", "pela hospedagem"),
            Dispensa("quem", "ti", "por quem"),
            Dispensa("natureza", "dados", "pela natureza"),
            Dispensa("gestao", "isolada", "pela gestão"),
        ),
    )
    todos = {"gestao": "isolada", "natureza": "dados", "quem": "ti", "hospedagens": ("saas",)}
    assert motivo_da_dispensa(p, ContextoDoAtivo(**todos)) == "pela gestão"
    assert motivo_da_dispensa(p, ContextoDoAtivo(**{**todos, "gestao": "ti"})) == "pela natureza"
    sem_natureza = {**todos, "gestao": "ti", "natureza": "produto_mercado"}
    assert motivo_da_dispensa(p, ContextoDoAtivo(**sem_natureza)) == "por quem"
    so_hospedagem = {**sem_natureza, "quem": "fornecedor"}
    assert motivo_da_dispensa(p, ContextoDoAtivo(**so_hospedagem)) == "pela hospedagem"


def test_dispensa_por_hospedagem_vale_quando_ele_roda_so_nela():
    """Provisório (PENDENCIAS): hospedagem dispensa quando é a única; nenhuma pergunta usa ainda."""
    p = Pergunta(
        id="x",
        camada=3,
        secao="donos",
        texto="Pergunta",
        nivel="intermediaria",
        dispensas=(Dispensa("hospedagem", "saas", "SaaS"),),
    )
    assert motivo_da_dispensa(p, contexto(hospedagens=("saas",))) == "SaaS"
    assert motivo_da_dispensa(p, contexto(hospedagens=("azure", "saas"))) is None
    assert motivo_da_dispensa(p, contexto(hospedagens=())) is None


@pytest.mark.parametrize("criticidade", ["Alta", "Crítica"])
def test_critico_na_intermediaria_pede_recuperacao_e_contingencia(criticidade):
    ctx = contexto(criticidade=criticidade)
    assert {"i5", "i8"} <= ids(obrigatorias(CATALOGO, ctx))


@pytest.mark.parametrize("criticidade", ["Média", "Baixa", None])
def test_nao_critico_na_intermediaria_nao_pede(criticidade):
    assert not {"i5", "i8"} & ids(obrigatorias(CATALOGO, contexto(criticidade=criticidade)))


def test_critico_na_basica_continua_sem_perguntas():
    assert obrigatorias(CATALOGO, contexto(profundidade="basica", criticidade="Alta")) == ()


def test_critico_respeita_a_dispensa():
    """Automação não responde o backup: crítica ou não, a i5 não vem."""
    pedidas = ids(obrigatorias(CATALOGO, contexto("automacao", criticidade="Alta")))
    assert "i5" not in pedidas
    assert "i8" in pedidas


def test_modulo_critico_responde_o_backup():
    """24/11/2026: o módulo responde; em branco, vale o do sistema principal."""
    pedidas = ids(obrigatorias(CATALOGO, contexto("modulo", criticidade="Alta")))
    assert {"i5", "i8"} <= pedidas


def test_componente_dispensa_usuarios_login_contingencia_e_retencao():
    ctx = contexto("componente", profundidade="profunda")
    for pid in ("o5", "s4", "i8", "s8"):
        assert motivo_da_dispensa(POR_ID[pid], ctx) == "componente técnico"


def test_dados_tem_texto_proprio_na_d1_e_dispensa_d3_o3_i11():
    from app.dominio.perguntas import resolver

    ctx = contexto("dados")
    assert resolver(POR_ID["d1"], ctx).texto == "De quais sistemas vêm os dados?"
    for pid in ("d3", "o3", "i11"):
        assert motivo_da_dispensa(POR_ID[pid], ctx) == "dados e analytics"


def test_sim_nao_e_evidencia():
    assert {p.id for p in CATALOGO if p.tipo_resposta == "sim_nao"} == {
        "d5",
        "o1",
        "i10",
        "i6",
        "s7",
        "s9",
    }
    com_evidencia = {"o3", "o4", "o8", "i4", "i5", "i10", "i11"}
    assert {p.id for p in CATALOGO if p.aceita_evidencia} == com_evidencia
    assert POR_ID["d5"].rotulo_do_complemento == "Qual?"
    assert POR_ID["i10"].rotulo_do_complemento is None
    assert "Não se aplica (interno)" not in POR_ID["o8"].opcoes
    assert "Fábrica de software contratada" in POR_ID["o2"].opcoes
