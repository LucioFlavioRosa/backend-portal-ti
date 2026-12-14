"""§6: derivados e reaproveitamento. Só o domínio; a gravação vem na etapa 4."""

from dataclasses import replace

import pytest

from app.dominio.derivados import (
    FonteDosDerivados,
    RespostaGravada,
    aplicar,
    derivados,
    reaproveitar,
)
from app.dominio.perguntas import ContextoDoAtivo, resolver

# O mecanismo dos derivados é testado com o catálogo de antes da 0042.
from tests.apoio_de_perguntas import CATALOGO_ANTES_DA_0042 as CATALOGO
from tests.apoio_de_perguntas import POR_ID_ANTES_DA_0042 as POR_ID

FONTE = FonteDosDerivados(
    triagem=("nao", "nao", "nao", "nao"),
    origens=("declarada",) * 4,
    gestao="ti",
    quem=None,
    hospedagens=("azure",),
    hospedagem_recusada=False,
)


def valores(fonte: FonteDosDerivados) -> dict[str, tuple[str, str]]:
    return {k: (d.valor, d.derivada_de) for k, d in derivados(fonte).items()}


def test_s1_nao_so_com_a_triagem_declarada():
    assert valores(FONTE)["s1"] == ("Não", "registro")


@pytest.mark.parametrize("origem", ["padrao", "confirmada", "alterada"])
def test_triagem_que_nao_foi_declarada_nao_gera_s1(origem):
    fonte = replace(FONTE, origens=("declarada", origem, "declarada", "declarada"))
    assert "s1" not in valores(fonte)


def test_triagem_sim_nao_gera_s1():
    assert "s1" not in valores(replace(FONTE, triagem=("nao", "sim", "nao", "nao")))


def test_nao_sei_nao_gera_s1():
    assert "s1" not in valores(replace(FONTE, triagem=("nao", "nao_sei", "nao", "nao")))


@pytest.mark.parametrize(
    ("gestao", "valor"),
    [
        ("fornecedor", "Fornecedor do produto"),
        ("compartilhada", "Área de negócio + TI"),
        ("isolada", "A própria área de negócio"),
    ],
)
def test_o2_pela_gestao(gestao, valor):
    assert valores(replace(FONTE, gestao=gestao))["o2"] == (valor, "registro")


def test_gestao_ti_nao_gera_o2():
    assert "o2" not in valores(FONTE)


@pytest.mark.parametrize(
    ("quem", "valor"),
    [("ti", "Equipe interna da Aegea"), ("fabrica", "Fábrica de software contratada")],
)
def test_o2_por_quem_construiu(quem, valor):
    """A c2 saiu da ficha; quem construiu passa a derivar a o2 (refinamento de campos, PR 3)."""
    fonte = replace(FONTE, quem=quem, natureza="desenvolvida")
    assert valores(fonte)["o2"] == (valor, "registro")
    assert "c2" not in valores(fonte)


def test_area_nao_gera_c2():
    assert "c2" not in valores(replace(FONTE, quem="area"))


def test_so_saas_gera_i11_i4_i5():
    v = valores(replace(FONTE, hospedagens=("saas",)))
    for pergunta in ("i11", "i4", "i5"):
        assert v[pergunta] == ("Responsabilidade do fornecedor (SaaS)", "onde_roda")


def test_saas_com_outra_hospedagem_nao_gera():
    assert "i4" not in valores(replace(FONTE, hospedagens=("saas", "azure")))


def test_saas_recusado_nao_gera():
    assert "i4" not in valores(replace(FONTE, hospedagens=("saas",), hospedagem_recusada=True))


CTX = ContextoDoAtivo(natureza="produto_mercado", profundidade="profunda", gestao="ti")


def _aplicar(fonte, gravadas, ctx=CTX):
    return aplicar(derivados(fonte), gravadas, CATALOGO, ctx)


def test_grava_o_derivado_onde_nao_ha_resposta():
    plano = _aplicar(FONTE, {})
    assert plano.gravar["s1"].valor == "Não"
    assert plano.gravar["s1"].derivada_de == "registro"
    assert plano.apagar == frozenset()


def test_resposta_de_pessoa_nunca_e_sobrescrita():
    gravadas = {"s1": RespostaGravada("Sim, CPF", "declarada", None)}
    plano = _aplicar(FONTE, gravadas)
    assert "s1" not in plano.gravar
    assert plano.apagar == frozenset()


def test_nao_sei_e_resposta_e_nao_e_sobrescrita():
    gravadas = {"s1": RespostaGravada("Não sei", "declarada", None)}
    assert "s1" not in _aplicar(FONTE, gravadas).gravar


def test_derivado_intacto_acompanha_a_fonte():
    antes = replace(FONTE, gestao="fornecedor")
    gravadas = {"o2": RespostaGravada("Fornecedor do produto", "derivada", "registro")}
    plano = _aplicar(replace(antes, gestao="isolada"), gravadas)
    assert plano.gravar["o2"].valor == "A própria área de negócio"


def test_derivado_sem_fonte_e_apagado():
    gravadas = {
        k: RespostaGravada("Responsabilidade do fornecedor (SaaS)", "derivada", "onde_roda")
        for k in ("i11", "i4", "i5")
    }
    plano = _aplicar(FONTE, gravadas)
    assert plano.apagar == {"i11", "i4", "i5"}


def test_derivado_igual_ao_gravado_nao_regrava():
    gravadas = {"s1": RespostaGravada("Não", "derivada", "registro")}
    plano = _aplicar(FONTE, gravadas)
    assert "s1" not in plano.gravar
    assert "s1" not in plano.apagar


def test_pergunta_dispensada_nao_recebe_derivado():
    ctx = replace(CTX, natureza="automacao")
    plano = _aplicar(replace(FONTE, hospedagens=("saas",)), {}, ctx)
    assert "i4" not in plano.gravar


def test_o_que_o_modulo_herda_nao_recebe_derivado():
    """O vazio do módulo vale a resposta do pai: o derivado não a esconde."""
    ctx = replace(CTX, natureza="modulo", herda_de="ERP Exemplo")
    plano = _aplicar(replace(FONTE, hospedagens=("saas",)), {}, ctx)
    assert not {"i4", "i5", "i11", "d2", "s3"} & plano.gravar.keys()


def test_modulo_sem_pai_conhecido_recebe_derivado():
    ctx = replace(CTX, natureza="modulo")
    plano = _aplicar(replace(FONTE, hospedagens=("saas",)), {}, ctx)
    assert "i4" in plano.gravar


# -- §6.2: o que muda na pergunta, sem gravar -----------------------------------


def _reaproveitada(pid, gravadas=None, **fatos):
    return reaproveitar(
        resolver(POR_ID[pid], CTX),
        FONTE if "fonte" not in fatos else fatos.pop("fonte"),
        resposta=(gravadas or {}).get(pid),
        **fatos,
    )


def test_s1_com_triagem_sim_tira_o_nao_e_explica():
    fonte = replace(FONTE, triagem=("nao", "sim", "nao", "nao"))
    r = _reaproveitada("s1", fonte=fonte)
    assert "Não" not in r.opcoes
    assert "guarda dados pessoais" in r.dica


def test_s1_com_triagem_sim_de_padrao_nao_muda():
    fonte = replace(
        FONTE,
        triagem=("nao", "sim", "nao", "nao"),
        origens=("declarada", "padrao", "declarada", "declarada"),
    )
    r = _reaproveitada("s1", fonte=fonte)
    assert "Não" in r.opcoes


def test_o2_na_gestao_ti_tira_a_propria_area():
    assert "A própria área de negócio" not in _reaproveitada("o2").opcoes


def test_o4_com_fornecedor_informado():
    assert "ACME Software" in _reaproveitada("o4", fornecedor="ACME Software").dica


def test_b1_nao_cita_quem_usa():
    assert "Áreas informadas" not in (_reaproveitada("b1").dica or "")


def test_i2_com_resumo_de_impacto():
    assert "para o faturamento" in _reaproveitada("i2", resumo_do_impacto="para o faturamento").dica


@pytest.mark.parametrize(
    ("derivada_de", "trecho"),
    [("registro", "das respostas do registro"), ("onde_roda", "Onde roda")],
)
def test_derivada_intacta_avisa_de_onde_veio(derivada_de, trecho):
    gravadas = {"s1": RespostaGravada("Não", "derivada", derivada_de)}
    r = _reaproveitada("s1", gravadas)
    assert trecho in r.dica
    assert "Corrija se não for o caso" in r.dica


def test_resposta_de_pessoa_nao_ganha_o_aviso():
    gravadas = {"s1": RespostaGravada("Não", "declarada", None)}
    assert "Preenchida a partir" not in (_reaproveitada("s1", gravadas).dica or "")


def test_derivado_em_pergunta_que_passou_a_ser_dispensada_e_apagado():
    """Depois de uma reclassificação para automação, `i11` não se aplica mais."""
    fonte = FonteDosDerivados(hospedagens=("saas",))
    saas = "Responsabilidade do fornecedor (SaaS)"
    gravadas = {"i11": RespostaGravada(saas, "derivada", "onde_roda")}
    ctx = replace(CTX, natureza="automacao")
    plano = _aplicar(fonte, gravadas, ctx)
    assert "i11" in plano.apagar
    assert "i11" not in plano.gravar


def test_resposta_de_pessoa_em_pergunta_dispensada_nao_e_apagada():
    fonte = FonteDosDerivados(hospedagens=("saas",))
    gravadas = {"i11": RespostaGravada("Até 1 h", "declarada")}
    ctx = replace(CTX, natureza="modulo")
    assert _aplicar(fonte, gravadas, ctx).apagar == frozenset()


def test_pergunta_esvaziada_recebe_o_derivado_de_novo():
    fonte = FonteDosDerivados(hospedagens=("saas",))
    gravadas = {"i11": RespostaGravada("", "declarada")}
    assert "i11" in _aplicar(fonte, gravadas).gravar


def test_pergunta_retirada_nao_ganha_nem_perde_derivado():
    """README de refinamento de campos, PR 2: a c2 saiu da ficha e a resposta dela fica."""
    ctx = ContextoDoAtivo(natureza="desenvolvida", profundidade="intermediaria", gestao="ti")
    intacta = {"c2": RespostaGravada("Time interno da Aegea", "derivada", "registro")}
    plano = aplicar({}, intacta, CATALOGO, ctx)
    assert "c2" not in plano.apagar
    novo = derivados(replace(FONTE, quem="ti"))
    assert "c2" not in aplicar(novo, {}, CATALOGO, ctx).gravar