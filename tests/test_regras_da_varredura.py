"""Varreduras na plataforma, V2: as regras da sugestão, sem banco."""

from datetime import date

import pytest

from app.dominio.divergencias import FatosDaFicha, abertas, divergencias
from app.dominio.impacto import Aresta, simular
from app.dominio.varredura import (
    Atual,
    ConflitoDaVarredura,
    Resultado,
    Sugestao,
    assinatura,
    decidir,
    texto_da_divergencia,
    texto_do_confirmado,
)

DEZ = date(2026, 11, 10)
QUATRO = date(2026, 11, 4)


def _sug(valor="Estados Unidos", fonte="azure", em=DEZ):
    return Sugestao(valor=valor, fonte=fonte, em=em, evidencia=None)


def test_sem_nada_na_ficha_vira_sugestao():
    assert decidir(None, _sug(), descartada=False) is Resultado.SUGERIDA
    vazia = Atual(valor="", origem="declarada")
    assert decidir(vazia, _sug(), descartada=False) is Resultado.SUGERIDA


def test_descartada_nao_volta():
    assert decidir(None, _sug(), descartada=True) is Resultado.JA_DESCARTADA


@pytest.mark.parametrize("origem", ["declarada", "derivada", "carga"])
def test_nao_sobrescreve_o_que_uma_pessoa_disse(origem):
    atual = Atual(valor="Brasil", origem=origem)
    assert decidir(atual, _sug(), descartada=False) is Resultado.DIVERGENCIA
    assert decidir(atual, _sug(valor=" brasil "), descartada=False) is Resultado.IGUAL


def test_varredura_sobre_varredura_a_mais_nova_vence():
    anterior = Atual(valor="Brasil", origem="varredura", fonte="azure", em=QUATRO)
    assert decidir(anterior, _sug(), descartada=False) is Resultado.SUBSTITUIU
    mesma = Atual(valor="Estados Unidos", origem="varredura", fonte="azure", em=DEZ)
    assert decidir(mesma, _sug(), descartada=False) is Resultado.IGUAL
    mais_nova = Atual(valor="Brasil", origem="varredura", fonte="azure", em=DEZ)
    assert decidir(mais_nova, _sug(em=QUATRO), descartada=False) is Resultado.IGUAL
    # Empate na data não é coleta mais nova: fica a que já estava (achado da revisão).
    assert decidir(mais_nova, _sug(), descartada=False) is Resultado.IGUAL


def test_textos():
    assert (
        texto_da_divergencia("azure", DEZ, "Estados Unidos", "Brasil")
        == "A varredura da Azure de 10/11/2026 indica Estados Unidos; a ficha diz Brasil."
    )
    assert texto_do_confirmado("entra", DEZ) == "Confirmado (varredura Entra ID de 10/11/2026)"


def test_assinatura_tem_fonte_e_valor_normalizado():
    esperada = "resposta:s2|azure|estados unidos"
    assert assinatura("resposta:s2", "azure", " Estados Unidos ") == esperada
    assert assinatura("resposta:s2", "azure", "X") != assinatura("resposta:s2", "entra", "X")


def test_dependencia_a_confirmar_so_entra_em_possiveis():
    """Cenário 10: a ligação da varredura não derruba ninguém; aparece como possível."""
    arestas = [
        Aresta("zendesk", "databricks", "infra", a_confirmar=True),
        Aresta("zendesk", "crm", "para"),
    ]
    s = simular("zendesk", arestas)
    assert "databricks" not in s.param
    assert "crm" in s.param
    assert [a.destino for a in s.possiveis["databricks"]] == ["databricks"]
    confirmada = simular("zendesk", [Aresta("zendesk", "databricks", "infra")])
    assert "databricks" in confirmada.param


def _conflito(valor="Estados Unidos", na_ficha="Brasil"):
    return ConflitoDaVarredura(
        alvo="resposta:s2",
        valor=valor,
        fonte="azure",
        em=DEZ,
        na_ficha=na_ficha,
        camada=3,
        assunto="Onde ficam os dados",
    )


def test_divergencia_da_varredura_tem_as_duas_saidas():
    """Cenário 7: a ficha diz Brasil, a varredura diz Estados Unidos."""
    [d] = divergencias(FatosDaFicha(varredura=(_conflito(),)))
    assert d.id == "varredura-s2"
    assert d.descricao == (
        "A varredura da Azure de 10/11/2026 indica Estados Unidos; a ficha diz Brasil."
    )
    [usar] = d.opcoes  # "Manter a ficha" é a resolução com justificativa (§8.5)
    assert (usar.tipo, usar.rotulo) == ("resposta", "Usar o valor da varredura")
    assert usar.patch == {"pergunta_id": "s2", "valor": "Estados Unidos"}


def test_divergencia_da_varredura_some_quando_a_ficha_concorda_ou_esvazia():
    assert divergencias(FatosDaFicha(varredura=(_conflito(na_ficha="estados unidos"),))) == []
    assert divergencias(FatosDaFicha(varredura=(_conflito(na_ficha=""),))) == []


def test_manter_a_ficha_nao_reabre_com_a_mesma_sugestao():
    """Cenário 8: a assinatura leva fonte e valor; outro valor reabre."""
    [d] = divergencias(FatosDaFicha(varredura=(_conflito(),)))
    resolvidas = {(d.id, d.assinatura)}
    assert abertas(divergencias(FatosDaFicha(varredura=(_conflito(),))), resolvidas) == []
    outra = divergencias(FatosDaFicha(varredura=(_conflito(valor="Irlanda"),)))
    assert abertas(outra, resolvidas) == outra


def test_divergencia_da_hospedagem_corrige_pelo_campo():
    c = ConflitoDaVarredura(
        alvo="hospedagem",
        valor="azure",
        fonte="azure",
        em=DEZ,
        na_ficha="onprem",
        camada=1,
        assunto="Onde roda",
    )
    [d] = divergencias(FatosDaFicha(varredura=(c,)))
    assert d.id == "varredura-hospedagem"
    assert (d.opcoes[0].tipo, d.opcoes[0].patch) == ("campo", {"hospedagens": ["azure"]})
