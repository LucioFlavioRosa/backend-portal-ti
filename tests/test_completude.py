"""§5.1 e §5.3: situação dos campos da Camada 1 e a conta da completude."""

from dataclasses import replace

import pytest

from app.dominio.completude import (
    PaisagemDoAtivo,
    campos_em_falta,
    completude,
    situacao_dos_campos,
)

COMPLETA = PaisagemDoAtivo(
    natureza="produto_mercado",
    gestao="ti",
    descricao="O que faz",
    responsavel_tecnico="Pessoa",
    cmdb="CI-1",
    n2="Equipe",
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
    # Os dados do modal de registro (Rodada AL, Q13); suporte interno: sem empresa terceira.
    familia="Família",
    fornecedor="Fornecedor",
    torre="torre",
    lider_da_torre="Líder",
    torre_tem_lider=True,
    owner_do_registro="Owner",
    bp="BP",
    acesso_canal="servicenow",
    suporte="Equipe interna da Aegea",
)
#: Os campos que contam na COMPLETA: os 7 aplicáveis da Camada 1, onde roda e 7 do modal
#: (a empresa terceira não se aplica ao suporte interno).
CONTADOS = 15


def campo(p: PaisagemDoAtivo, nome: str) -> str:
    return situacao_dos_campos(p)[nome]


def test_tudo_preenchido_esta_ok_e_ferramenta_nao_se_aplica():
    s = situacao_dos_campos(COMPLETA)
    assert s.pop("ferramenta_da_automacao") == "na"
    # Opcional, fora da completude e sem "Faltando" (refinamento de campos, §6.1).
    assert s.pop("acesso_suporte") == "opcional"
    assert s.pop("empresa_terceira") == "na"
    # O tipo declarado só conta com "Não sei" (CA-308).
    assert s.pop("natureza_declarada") == "na"
    # "Quem usa" saiu das regras: não se aplica a nenhum ativo.
    assert "area" not in s
    assert set(s.values()) == {"ok"}
    assert len(s) == 18


@pytest.mark.parametrize(
    ("ajuste", "nome", "esperado"),
    [
        # Refinamento de campos, §6.1: o que veio do registro e a CMDB não ficam "Faltando".
        ({"descricao": ""}, "o_que_faz", "opcional"),
        ({"responsavel_tecnico": None}, "responsavel_tecnico", "falta"),
        ({"cmdb": None}, "cmdb", "opcional"),
        ({"cmdb": None, "gestao": "isolada"}, "cmdb", "na"),
        ({"n2": None}, "n2", "falta"),
        ({"situacao": "confirmar"}, "situacao", "opcional"),
        ({"funcoes_confirmadas": False}, "funcoes", "ok"),
        ({"funcoes_confirmadas": False, "tem_funcoes": False}, "funcoes", "falta"),
        ({"hospedagem_confirmada": False}, "onde_roda", "ok"),
        ({"hospedagem_confirmada": False, "hospedagens": ("confirmar",)}, "onde_roda", "falta"),
        ({"hospedagem_confirmada": False, "hospedagens": ()}, "onde_roda", "ok"),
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
        ({"natureza": "automacao"}, "ferramenta_da_automacao", "opcional"),
        (
            {"natureza": "automacao", "ferramenta_da_automacao": "Outra"},
            "ferramenta_da_automacao",
            "ok",
        ),
    ],
)
def test_situacao_de_cada_campo(ajuste, nome, esperado):
    assert campo(replace(COMPLETA, **ajuste), nome) == esperado


def test_extensao_dados_e_low_code_nao_informam_tecnologias():
    """Refinamento de campos, §6.1 (substitui a P13): vêm do principal ou da plataforma."""
    assert campo(replace(COMPLETA, natureza="extensao"), "tecnologias") == "na"
    assert campo(replace(COMPLETA, natureza="dados"), "tecnologias") == "na"
    low_code = replace(COMPLETA, natureza="desenvolvida", quem="area")
    assert campo(low_code, "tecnologias") == "na"


def test_fora_da_ti_o_owner_e_proposta_de_responsavel_tecnico():
    p = replace(COMPLETA, gestao="fornecedor", responsavel_tecnico=None, owner="Dono do N2")
    assert campo(p, "responsavel_tecnico") == "proposta"
    assert campo(replace(p, gestao="ti"), "responsavel_tecnico") == "falta"


def test_completude_total():
    assert completude(COMPLETA, obrigatorias=("a", "b"), respondidas=("a", "b")) == 1


def test_a_formula_com_proposta_e_pergunta_sem_resposta():
    p = replace(COMPLETA, criticidade_origem="derivada", tolerancia=None, cmdb=None)
    # Os que contam: 13 ok + 0,5 da criticidade proposta + 0 da tolerância; a CMDB vazia
    # não pesa. 2 perguntas, 1 respondida.
    esperado = (CONTADOS - 2 + 0.5 + 1) / (CONTADOS + 2)
    assert completude(p, obrigatorias=("a", "b"), respondidas=("a",)) == pytest.approx(esperado)


def test_sem_funcao_de_negocio_e_faltando_e_pesa_na_completude():
    p = replace(COMPLETA, tem_funcoes=False)
    assert "funcoes" in campos_em_falta(p)
    assert completude(p, obrigatorias=(), respondidas=()) == pytest.approx(
        (CONTADOS - 1) / CONTADOS
    )


def test_componente_nao_tem_funcoes_na_conta():
    p = replace(COMPLETA, natureza="componente", tem_funcoes=False)
    assert "funcoes" not in campos_em_falta(p)


def test_quem_nao_foi_pedida_nao_soma():
    assert completude(COMPLETA, obrigatorias=("a",), respondidas=("a", "extra")) == 1


def test_campo_que_nao_se_aplica_sai_do_denominador():
    p = replace(COMPLETA, gestao="isolada", cmdb=None)
    assert completude(p, obrigatorias=(), respondidas=()) == 1


def test_ativo_que_nao_e_sistema_vale_1():
    p = replace(COMPLETA, tipo="outro", descricao="")
    assert completude(p, obrigatorias=("a",), respondidas=()) == 1


# -- `tecnologias_na_completude` ----------------------------------------------------------

SEM_TECNOLOGIA = replace(COMPLETA, origens_das_tecnologias=())


def test_com_a_configuracao_ligada_tecnologia_vazia_falta_e_pesa():
    assert campo(SEM_TECNOLOGIA, "tecnologias") == "falta"
    assert "tecnologias" in campos_em_falta(SEM_TECNOLOGIA)
    assert completude(SEM_TECNOLOGIA, obrigatorias=[], respondidas=[]) < 1.0


def test_com_a_configuracao_desligada_tecnologias_nao_se_aplica_nem_pesa():
    fora = replace(SEM_TECNOLOGIA, tecnologias_na_completude=False)
    assert campo(fora, "tecnologias") == "na"
    assert "tecnologias" not in campos_em_falta(fora)
    assert completude(fora, obrigatorias=[], respondidas=[]) == 1.0


def test_desligada_a_tecnologia_ligada_tambem_sai_do_denominador():
    fora = replace(COMPLETA, criticidade=None, tecnologias_na_completude=False)
    dentro = replace(COMPLETA, criticidade=None)
    assert completude(dentro, obrigatorias=[], respondidas=[]) == pytest.approx(
        (CONTADOS - 1) / CONTADOS
    )
    assert completude(fora, obrigatorias=[], respondidas=[]) == pytest.approx(
        (CONTADOS - 2) / (CONTADOS - 1)
    )


@pytest.mark.parametrize("com_tecnologias, total", [(True, 7), (False, 6)])
def test_o_total_de_campos_aplicaveis_cai_em_um_sem_tecnologias(com_tecnologias, total):
    from app.dominio.completude import campos_aplicaveis_da_camada_1
    from app.dominio.perguntas import ContextoDoAtivo

    ctx = ContextoDoAtivo(natureza="produto_mercado", hospedagens=("azure",))
    campos = campos_aplicaveis_da_camada_1(ctx, com_tecnologias=com_tecnologias)
    assert len(campos) == total
    assert ("tecnologias" in campos) is com_tecnologias


# -- FN-1: o "Não sei" dos campos na completude (CA-306, CA-308) --------------------------

#: O código do "Não sei" e o que o deixa sem valor na COMPLETA (o mesmo nome na completude).
SEM_VALOR_NA_COMPLETUDE = {
    "familia": {"familia": None},
    "fornecedor": {"fornecedor": None},
    # A torre dispensa o líder e o N2: tem o teste dela, CA-306.
    "lider_da_torre": {"lider_da_torre": None},
    "n2": {"n2": None},
    "responsavel_tecnico": {"responsavel_tecnico": None},
    "bp": {"bp": None},
    "responsavel_negocio": {"responsavel_negocio": None},
    "criticidade": {"criticidade": None},
    "tolerancia": {"tolerancia": None},
    "funcoes": {"tem_funcoes": False},
    "acesso_canal": {"acesso_canal": None},
    "onde_roda": {"hospedagens": ("confirmar",)},
}


@pytest.mark.parametrize("codigo", list(SEM_VALOR_NA_COMPLETUDE))
def test_ca308_campo_marcado_tem_o_estado_nao_sei_peso_zero_e_conta_uma_pendencia(codigo):
    sem_valor = replace(COMPLETA, **SEM_VALOR_NA_COMPLETUDE[codigo])
    marcado = replace(sem_valor, nao_sei=frozenset({codigo}))

    assert campo(marcado, codigo) == "nao_sei"
    assert campos_em_falta(marcado) == [codigo]
    assert completude(marcado, obrigatorias=(), respondidas=()) == pytest.approx(
        completude(sem_valor, obrigatorias=(), respondidas=())
    )


def test_ca308_empresa_terceira_marcada_fica_em_nao_sei():
    terceiro = replace(COMPLETA, suporte="Fornecedor do produto", empresa_terceira=None)
    marcado = replace(terceiro, nao_sei=frozenset({"empresa_terceira"}))
    assert campo(marcado, "empresa_terceira") == "nao_sei"
    assert campos_em_falta(marcado) == ["empresa_terceira"]


def test_ca308_a_marca_vence_a_proposta_da_triagem():
    proposta = replace(COMPLETA, criticidade="Alta", criticidade_origem="derivada")
    assert campo(replace(proposta, nao_sei=frozenset({"criticidade"})), "criticidade") == (
        "nao_sei"
    )


def test_ca306_torre_em_nao_sei_dispensa_lider_e_n2_e_conta_uma_pendencia():
    p = replace(
        COMPLETA,
        torre=None,
        lider_da_torre=None,
        torre_tem_lider=False,
        n2=None,
        nao_sei=frozenset({"torre"}),
    )
    assert (campo(p, "lider_da_torre"), campo(p, "n2")) == ("na", "na")
    assert campos_em_falta(p) == ["torre"]
    # O líder e o N2 saem da conta; a torre fica, com peso 0.
    assert completude(p, obrigatorias=(), respondidas=()) == pytest.approx(
        (CONTADOS - 3) / (CONTADOS - 2)
    )


def test_ca308_sem_marca_nada_muda_para_o_ativo_de_hoje():
    vazio = replace(COMPLETA, familia=None, torre=None, n2=None)
    assert vazio.nao_sei == frozenset()
    assert campos_em_falta(vazio) == ["n2", "familia", "torre"]


def test_ca308_tipo_declarado_marcado_e_pendencia_e_sem_marca_nao_conta():
    """O tipo declarado não entra na completude, a não ser em "Não sei": aí é pendência."""
    sem_marca = COMPLETA
    marcado = replace(sem_marca, nao_sei=frozenset({"natureza_declarada"}))
    assert campo(sem_marca, "natureza_declarada") == "na"
    assert campos_em_falta(sem_marca) == []
    assert campo(marcado, "natureza_declarada") == "nao_sei"
    assert campos_em_falta(marcado) == ["natureza_declarada"]
    assert completude(marcado, obrigatorias=(), respondidas=()) < 1
