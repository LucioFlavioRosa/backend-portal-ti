"""Varreduras na plataforma, V3: as regras do uso medido, sem banco."""

from datetime import date

import pytest

from app.dominio.divergencias import FatosDaFicha, divergencias
from app.dominio.erros import RegraViolada
from app.dominio.uso import Medicao, antiga, conferir, vale_a_nova

HOJE = date(2026, 11, 18)


def _m(sem_uso=False, acessos=None, em=date(2026, 11, 8), origem="declarada", fonte=None):
    return Medicao(
        pessoas_que_usam=None,
        acessos_30d=acessos,
        sem_uso_90d=sem_uso,
        medido_em=em,
        origem=origem,
        fonte=fonte,
    )


def test_acesso_no_mes_e_sem_uso_e_incoerente():
    """Cenário 14."""
    with pytest.raises(RegraViolada, match="teve acessos nos últimos 30 dias"):
        conferir(_m(sem_uso=True, acessos=10), HOJE)
    conferir(_m(sem_uso=True, acessos=0), HOJE)


def test_medicao_no_futuro_e_recusada():
    with pytest.raises(RegraViolada, match="futuro"):
        conferir(_m(em=date(2026, 11, 19)), HOJE)


def test_varredura_mais_velha_nao_substitui_a_declarada():
    """Cenário 17: declarada em 15/11, varredura coletada em 04/11."""
    declarada = _m(em=date(2026, 11, 15))
    varredura = _m(em=date(2026, 11, 4), origem="varredura", fonte="databricks")
    assert not vale_a_nova(declarada, varredura)
    assert vale_a_nova(declarada, _m(em=date(2026, 11, 16), origem="varredura", fonte="entra"))
    assert vale_a_nova(None, varredura)


def test_a_pessoa_sempre_grava_a_sua():
    atual = _m(em=date(2026, 11, 15), origem="varredura", fonte="entra")
    assert vale_a_nova(atual, _m(em=date(2026, 11, 1)))


def test_medicao_antiga_so_a_partir_de_180_dias():
    """Cenário 16."""
    assert not antiga(date(2026, 6, 21), HOJE)  # 150 dias
    assert antiga(date(2026, 5, 21), HOJE)  # 181 dias


def _fatos(situacao, medicao):
    return FatosDaFicha(
        situacao=situacao,
        rotulos_de_situacao={"em-uso": "Em produção", "desativado": "Descontinuado"},
        uso=medicao,
        hoje=HOJE,
    )


def test_em_producao_sem_uso_abre_divergencia():
    """Cenário 15: medido há 10 dias."""
    [d] = divergencias(_fatos("em-uso", _m(sem_uso=True, em=date(2026, 11, 8))))
    assert d.id == "uso-situacao"
    assert d.descricao == (
        "A medição de 08/11/2026 indica que ele está sem uso há mais de 90 dias, "
        "mas a situação é Em produção."
    )
    assert [(o.tipo, dict(o.patch)) for o in d.opcoes] == [
        ("campo", {"situacao": "substituicao"})
    ]


def test_medicao_de_mais_de_120_dias_nao_abre_divergencia():
    """Cenário 16: medido há 150 dias."""
    assert divergencias(_fatos("em-uso", _m(sem_uso=True, em=date(2026, 6, 21)))) == []


def test_descontinuado_com_acessos_abre_divergencia_sem_correcao():
    [d] = divergencias(_fatos("desativado", _m(acessos=12)))
    assert d.descricao == "Ele está como Descontinuado, mas teve 12 acessos nos últimos 30 dias."
    assert d.opcoes == ()  # P23: ninguém reativa; resta manter com justificativa (P61)


def test_assinatura_muda_com_a_medicao():
    a = divergencias(_fatos("em-uso", _m(sem_uso=True, em=date(2026, 11, 8))))[0]
    b = divergencias(_fatos("em-uso", _m(sem_uso=True, em=date(2026, 11, 9))))[0]
    assert a.assinatura != b.assinatura
