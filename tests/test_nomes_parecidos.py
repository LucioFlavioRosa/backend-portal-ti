"""A semelhança de nomes é a do `pg_trgm`, calculada sem o banco."""

from __future__ import annotations

import pytest

from app.dominio.nomes_parecidos import (
    LIMIAR_DE_SEMELHANCA,
    parecidos_com,
    semelhanca,
    trigramas,
)


def _entre(a: str, b: str) -> float:
    return semelhanca(trigramas(a), trigramas(b))


def test_os_trigramas_cercam_cada_palavra_de_espacos():
    assert trigramas("word") == {"  w", " wo", "wor", "ord", "rd "}


def test_a_semelhanca_confere_com_o_exemplo_da_documentacao_do_pg_trgm():
    """`similarity('word', 'two words')` é 0,363636 na documentação da extensão."""
    assert _entre("word", "two words") == pytest.approx(4 / 11)


def test_nome_igual_vale_um_e_sem_nada_em_comum_vale_zero():
    assert _entre("Faturamento", "faturamento") == 1.0
    assert _entre("Faturamento", "Zzzz") == 0.0


def test_pontuacao_e_caixa_nao_mudam_a_semelhanca():
    assert _entre("SAP S/4-HANA", "sap s 4 hana") == 1.0


def test_texto_sem_letra_nem_digito_nao_se_parece_com_nada():
    assert trigramas("--- ___") == frozenset()
    assert _entre("---", "---") == 0.0


def test_um_s_a_mais_ainda_e_parecido():
    assert _entre("Sistema de Faturamento", "Sistema de Faturamentos") >= LIMIAR_DE_SEMELHANCA


def test_parecidos_vem_do_mais_ao_menos_parecido_e_respeita_o_teto():
    candidatos = ["Faturamento Web", "Faturamento", "Contabilidade", "Faturamentos"]

    achados = parecidos_com("Faturamento", candidatos, nome_de=str, teto=2)

    assert achados == ["Faturamento", "Faturamentos"]


def test_quem_nao_passa_do_corte_fica_de_fora():
    assert parecidos_com("Faturamento", ["Contabilidade"], nome_de=str, teto=5) == []
