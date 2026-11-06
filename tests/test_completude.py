"""§5.1 e §5.3: situação dos campos da Camada 1 e a conta da completude."""

from dataclasses import replace

import pytest

from app.dominio.completude import PaisagemDoAtivo, completude, situacao_dos_campos

COMPLETA = PaisagemDoAtivo(
    natureza="produto_mercado",
    gestao="ti",
    descricao="O que faz",
    responsavel_tecnico="Pessoa",
    cmdb="CI-1",
    n2="Equipe",
    tem_area=True,
    situacao="em-uso",
    funcoes_confirmadas=True,
    tem_funcoes=True,
    hospedagem_confirmada=True,
    hospedagens=("azure",),
    responsavel_negocio="Outra",
    criticidade="Alta",
    tolerancia="Até 1 h",
    origens_das_tecnologias=("pessoa",),
    ferramenta_da_automacao=None,
)


def campo(p: PaisagemDoAtivo, nome: str) -> str:
    return situacao_dos_campos(p)[nome]


def test_tudo_preenchido_esta_ok_e_ferramenta_nao_se_aplica():
    s = situacao_dos_campos(COMPLETA)
    assert s.pop("ferramenta_da_automacao") == "na"
    assert set(s.values()) == {"ok"}
    assert len(s) == 12


@pytest.mark.parametrize(
    ("ajuste", "nome", "esperado"),
    [
        ({"descricao": ""}, "o_que_faz", "falta"),
        ({"responsavel_tecnico": None}, "responsavel_tecnico", "falta"),
        ({"cmdb": None}, "cmdb", "falta"),
        ({"cmdb": None, "gestao": "isolada"}, "cmdb", "na"),
        ({"n2": None}, "n2", "falta"),
        ({"tem_area": False}, "area", "falta"),
        ({"situacao": "confirmar"}, "situacao", "falta"),
        ({"funcoes_confirmadas": False}, "funcoes", "proposta"),
        ({"funcoes_confirmadas": False, "tem_funcoes": False}, "funcoes", "falta"),
        ({"hospedagem_confirmada": False}, "onde_roda", "proposta"),
        ({"hospedagem_confirmada": False, "hospedagens": ("confirmar",)}, "onde_roda", "falta"),
        ({"hospedagem_confirmada": False, "hospedagens": ()}, "onde_roda", "proposta"),
        ({"situacao": None}, "situacao", "ok"),
        ({"responsavel_negocio": None}, "responsavel_negocio", "falta"),
        ({"criticidade": None}, "criticidade", "falta"),
        ({"tolerancia": None}, "tolerancia", "falta"),
        ({"origens_das_tecnologias": ()}, "tecnologias", "falta"),
        ({"origens_das_tecnologias": ("exemplo",)}, "tecnologias", "falta"),
        ({"origens_das_tecnologias": ("proposta",)}, "tecnologias", "proposta"),
        ({"origens_das_tecnologias": ("proposta", "pessoa")}, "tecnologias", "ok"),
        ({"hospedagens": ("saas",)}, "tecnologias", "na"),
        ({"natureza": "modulo"}, "tecnologias", "na"),
        ({"natureza": "automacao"}, "ferramenta_da_automacao", "falta"),
        (
            {"natureza": "automacao", "ferramenta_da_automacao": "Outra"},
            "ferramenta_da_automacao",
            "ok",
        ),
    ],
)
def test_situacao_de_cada_campo(ajuste, nome, esperado):
    assert campo(replace(COMPLETA, **ajuste), nome) == esperado


def test_decisao_p13_extensao_informa_tecnologias():
    """P13 de `PENDENCIAS.md`: o protótipo dispensaria a extensão da Aegea; as regras, não."""
    assert campo(replace(COMPLETA, natureza="extensao"), "tecnologias") == "ok"


def test_fora_da_ti_o_owner_e_proposta_de_responsavel_tecnico():
    p = replace(COMPLETA, gestao="fornecedor", responsavel_tecnico=None, owner="Dono do N2")
    assert campo(p, "responsavel_tecnico") == "proposta"
    assert campo(replace(p, gestao="ti"), "responsavel_tecnico") == "falta"


def test_completude_total():
    assert completude(COMPLETA, obrigatorias=("a", "b"), respondidas=("a", "b")) == 1


def test_a_formula_com_proposta_e_pergunta_sem_resposta():
    p = replace(COMPLETA, funcoes_confirmadas=False, criticidade=None)
    # 12 campos aplicáveis: 10 ok + 0,5 de proposta + 0; 2 perguntas, 1 respondida.
    assert completude(p, obrigatorias=("a", "b"), respondidas=("a",)) == pytest.approx(11.5 / 14)


def test_nao_sei_conta_como_respondida_e_quem_nao_foi_pedida_nao_soma():
    assert completude(COMPLETA, obrigatorias=("a",), respondidas=("a", "extra")) == 1


def test_campo_que_nao_se_aplica_sai_do_denominador():
    p = replace(COMPLETA, gestao="isolada", cmdb=None)
    assert completude(p, obrigatorias=(), respondidas=()) == 1


def test_ativo_que_nao_e_sistema_vale_1():
    p = replace(COMPLETA, tipo="outro", descricao="")
    assert completude(p, obrigatorias=("a",), respondidas=()) == 1
