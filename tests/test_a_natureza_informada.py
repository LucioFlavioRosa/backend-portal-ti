"""CA-443: o tipo informado que vale no lugar do das respostas leva derivados coerentes com ele.

Regra pura (`classificacao_informada`): o sistema principal e o subtipo saem das respostas como
foram dadas; o que o tipo precisa e as respostas não dão recusa, sem adivinhar.
"""

from __future__ import annotations

import pytest

from app.dominio.classificacao import RespostasDoRegistro, classificacao_informada
from app.dominio.erros import RegraViolada

PAI = "11111111-1111-1111-1111-111111111111"


def test_ca443_modulo_informado_usa_o_principal_da_regua():
    r = RespostasDoRegistro(campo="nao", dentro="sim", pai=PAI, quem_dentro="outro")

    c = classificacao_informada("modulo", r, rotulo="Módulo de plataforma")

    assert (c.natureza, c.pai, c.subtipo, c.parte_de) == ("modulo", PAI, None, None)


@pytest.mark.parametrize(("quem_dentro", "subtipo"), [("outro", "terceiro"), ("aegea", "aegea")])
def test_ca443_extensao_informada_tira_o_subtipo_de_quem_fez_a_parte(quem_dentro, subtipo):
    r = RespostasDoRegistro(campo="nao", dentro="sim", pai=PAI, quem_dentro=quem_dentro)

    c = classificacao_informada("extensao", r, rotulo="Extensão de plataforma")

    assert (c.natureza, c.pai, c.subtipo) == ("extensao", PAI, subtipo)


@pytest.mark.parametrize("natureza", ["modulo", "extensao"])
def test_ca443_modulo_ou_extensao_sem_principal_recusa_dizendo_o_que_falta(natureza):
    r = RespostasDoRegistro(campo="nao", dentro="nao", uso="e", quem="fornecedor")

    with pytest.raises(RegraViolada) as erro:
        classificacao_informada(natureza, r, rotulo="Extensão de plataforma")

    assert erro.value.campo == "natureza_que_vale"
    assert "Para valer Extensão de plataforma" in str(erro.value)
    assert "sistema principal" in str(erro.value)


def test_ca443_extensao_sem_saber_quem_fez_a_parte_recusa():
    r = RespostasDoRegistro(campo="nao", dentro="sim", pai=PAI, quem_dentro="mesmo")

    with pytest.raises(RegraViolada) as erro:
        classificacao_informada("extensao", r, rotulo="Extensão de plataforma")

    assert erro.value.campo == "natureza_que_vale"
    assert "quem fez esta parte" in str(erro.value)


def test_ca443_outro_tipo_informado_fica_sem_principal_mesmo_rodando_dentro_de_outro():
    r = RespostasDoRegistro(campo="nao", dentro="sim", pai=PAI, quem_dentro="mesmo")

    c = classificacao_informada("produto_mercado", r, rotulo="Produto de mercado")

    assert (c.natureza, c.pai, c.subtipo, c.parte_de) == ("produto_mercado", None, None, None)
