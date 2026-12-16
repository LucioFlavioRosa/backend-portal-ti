"""CA-303 e CA-304: o "Não sei" nos campos do registro (rodada FN, etapa FN-1, D2, D6, D7).

A regra pura vem primeiro, sem banco; o HTTP e o banco, depois.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.dominio.dados_do_registro import RegistroParaConferir, faltas_do_registro
from app.dominio.erros import RegraViolada
from app.dominio.nao_sei import CAMPOS_COM_NAO_SEI, conferir_marcas, marcas_que_valem

#: Um registro em que tudo foi respondido, com torre que tem líder e N2.
RESPONDIDO = RegistroParaConferir(
    familia="SAP",
    natureza_declarada="produto_mercado",
    fornecedor="SAP SE",
    torre_id="t",
    lider_da_torre_id="l",
    torre_tem_lider=True,
    n2_id="n2",
    torre_tem_n2=True,
    owner=True,
    tecnico=True,
    bp_n2_id="bp",
    bp_nao_se_aplica=False,
    negocio=True,
    negocio_nao_se_aplica=False,
    criticidade="Alta",
    tolerancia="Até 4 horas",
    funcoes=True,
    pede_funcoes=True,
    gestao="ti",
    acesso_canal="servicenow",
    onde_roda=True,
    suporte="Fornecedor do produto",
    empresa_terceira="Empresa X",
)

#: Cada código da lista, e o que o deixa sem resposta no registro respondido.
SEM_RESPOSTA = {
    "familia": {"familia": " "},
    "natureza_declarada": {"natureza_declarada": None},
    "fornecedor": {"fornecedor": ""},
    "torre": {"torre_id": None, "torre_tem_lider": False, "torre_tem_n2": False},
    "lider_da_torre": {"lider_da_torre_id": None},
    "n2": {"n2_id": None},
    "responsavel_tecnico": {"tecnico": False},
    "bp": {"bp_n2_id": None},
    "responsavel_negocio": {"negocio": False},
    "criticidade": {"criticidade": None},
    "tolerancia": {"tolerancia": None},
    "funcoes": {"funcoes": False},
    "empresa_terceira": {"empresa_terceira": None},
    "acesso_canal": {"acesso_canal": None},
    "onde_roda": {"onde_roda": False},
}


def test_ca303_a_lista_fechada_e_a_do_plano_na_ordem_do_modal():
    assert list(SEM_RESPOSTA) == list(CAMPOS_COM_NAO_SEI)


def test_ca302_registro_respondido_nao_tem_falta():
    assert faltas_do_registro(RESPONDIDO) == []


@pytest.mark.parametrize("codigo", [c for c in SEM_RESPOSTA if c != "bp"])
def test_ca303_sem_valor_e_sem_marca_falta_com_a_frase_do_nao_sei(codigo):
    """CA-362: o BP de negócio sai da lista: vazio nunca é falta (só pendência)."""
    faltas = faltas_do_registro(replace(RESPONDIDO, **SEM_RESPOSTA[codigo]))
    assert [f.campo for f in faltas] == [codigo]
    assert faltas[0].detalhe.endswith("ou marque Não sei."), faltas[0].detalhe


@pytest.mark.parametrize("codigo", list(SEM_RESPOSTA))
def test_ca303_sem_valor_e_com_a_marca_nao_falta(codigo):
    r = replace(RESPONDIDO, **SEM_RESPOSTA[codigo], nao_sei=frozenset({codigo}))
    assert faltas_do_registro(r) == []


def test_ca302_todas_as_faltas_saem_na_ordem_do_modal_cada_uma_com_o_campo():
    vazio = replace(
        RESPONDIDO,
        **{k: v for mudar in SEM_RESPOSTA.values() for k, v in mudar.items()},
        owner=False,
        gestao=None,
    )
    campos = [f.campo for f in faltas_do_registro(vazio)]
    assert campos == [
        "familia",
        "natureza_declarada",
        "fornecedor",
        "torre",
        "owner",
        "responsavel_tecnico",
        "responsavel_negocio",
        "criticidade",
        "tolerancia",
        "funcoes",
        "modelo_gestao",
        "empresa_terceira",
        "acesso_canal",
        "onde_roda",
    ]


def test_ca304_owner_falta_sem_oferecer_nao_sei():
    [falta] = faltas_do_registro(replace(RESPONDIDO, owner=False))
    assert (falta.campo, falta.detalhe) == ("owner", "Escolha o Owner do ativo.")


def test_ca305_gestao_em_nao_sei_nao_falta_e_sem_resposta_falta():
    assert faltas_do_registro(replace(RESPONDIDO, gestao="ns")) == []
    [falta] = faltas_do_registro(replace(RESPONDIDO, gestao=None))
    assert falta.campo == "modelo_gestao"
    assert falta.detalhe == "Escolha o modelo de gestão ou marque Não sei."


def test_ca307_tecnico_e_obrigatorio_ou_nao_sei():
    [falta] = faltas_do_registro(replace(RESPONDIDO, tecnico=False))
    assert falta.campo == "responsavel_tecnico"
    assert falta.detalhe == "Escolha o responsável técnico ou marque Não sei."


def test_ca306_torre_em_nao_sei_dispensa_lider_e_n2_no_registro():
    r = replace(
        RESPONDIDO,
        torre_id=None,
        lider_da_torre_id=None,
        n2_id=None,
        torre_tem_lider=False,
        torre_tem_n2=False,
        nao_sei=frozenset({"torre"}),
    )
    assert faltas_do_registro(r) == []


def test_ca362_bp_de_negocio_vazio_nao_e_falta_e_o_nao_sei_segue_valendo():
    """CA-362 (era CA-303: BP de negócio vazio era falta com a frase dos três estados)."""
    assert faltas_do_registro(replace(RESPONDIDO, bp_n2_id=None)) == []
    assert faltas_do_registro(replace(RESPONDIDO, bp_n2_id=None, bp_nao_se_aplica=True)) == []
    assert faltas_do_registro(replace(RESPONDIDO, bp_n2_id=None, nao_sei=frozenset({"bp"}))) == []


# -- as marcas: lista fechada, exclusão e o que vence ------------------------------------


def _respondidos(**sim: bool) -> dict[str, bool]:
    return {c: sim.get(c, False) for c in CAMPOS_COM_NAO_SEI}


def test_ca303_codigo_fora_da_lista_e_recusado_com_o_campo_das_marcas():
    with pytest.raises(RegraViolada) as erro:
        conferir_marcas(["familia", "cor_favorita"], _respondidos())
    assert erro.value.campo == "campos_nao_sei"


def test_ca303_codigo_repetido_e_recusado():
    with pytest.raises(RegraViolada) as erro:
        conferir_marcas(["familia", "familia"], _respondidos())
    assert erro.value.campo == "campos_nao_sei"


@pytest.mark.parametrize("codigo", list(CAMPOS_COM_NAO_SEI))
def test_ca303_valor_e_marca_juntos_sao_recusados_no_campo(codigo):
    with pytest.raises(RegraViolada, match="não os dois") as erro:
        conferir_marcas([codigo], _respondidos(**{codigo: True}))
    assert erro.value.campo == codigo


@pytest.mark.parametrize("codigo", ["nome", "descricao", "situacao", "produto", "owner"])
def test_ca304_nome_descricao_status_produto_e_owner_recusam_nao_sei(codigo):
    with pytest.raises(RegraViolada, match="não aceita “Não sei”") as erro:
        conferir_marcas([codigo], _respondidos())
    assert erro.value.campo == codigo


def test_ca306_torre_em_nao_sei_tira_as_marcas_do_lider_e_do_n2():
    marcas = ["torre", "lider_da_torre", "n2"]
    assert marcas_que_valem(marcas, **_SEM_REGRA) == {"torre"}


def test_a_heranca_de_onde_roda_vence_a_marca():
    marcas = ["onde_roda", "familia"]
    assert marcas_que_valem(marcas, **{**_SEM_REGRA, "herda_onde_roda": True}) == {"familia"}


_SEM_REGRA = {"herda_onde_roda": False, "pede_funcoes": True, "pede_empresa": True}


@pytest.mark.parametrize(
    ("regra", "sai"),
    [({"pede_funcoes": False}, "funcoes"), ({"pede_empresa": False}, "empresa_terceira")],
)
def test_q3_a_marca_do_campo_que_nao_se_aplica_sai(regra, sai):
    """Funções no componente e empresa terceira no suporte interno: a marca não vale (Q3)."""
    marcas = ["funcoes", "empresa_terceira", "familia"]
    assert sai not in marcas_que_valem(marcas, **{**_SEM_REGRA, **regra})
