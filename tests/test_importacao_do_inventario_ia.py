"""Regras puras da importação do inventário de IA (IA-3): data sugerida, avisos, estados."""

from __future__ import annotations

from datetime import date

import pytest

from app.dominio import importacao_do_inventario_ia as regra
from app.dominio.erros import Conflito
from app.dominio.leitura_do_inventario_ia import AvisoEmitido, Rejeicao, Resultado

HOJE = date(2026, 12, 8)


@pytest.mark.parametrize(
    ("nome", "esperada"),
    [
        ("Agents_2026-11-24_15_01_59.csv", date(2026, 11, 24)),
        ("relatorio_2026-13-40_e_2026-11-05.csv", date(2026, 11, 5)),
        ("EntitlementConsumption_MCSMessages_180 2.csv", HOJE),
        (None, HOJE),
    ],
)
def test_data_de_referencia_sai_do_nome_ou_do_dia(nome, esperada):
    assert regra.data_de_referencia_sugerida(nome, HOJE) == esperada


def _resultado(rejeitadas=0, avisos=()):
    resultado = Resultado("usuarios_ativos", linhas=[{}] * 4)
    resultado.rejeitadas = [Rejeicao(n, "motivo") for n in range(rejeitadas)]
    resultado.avisos = list(avisos)
    return resultado


def test_avisos_na_ordem_da_tela_e_todos_pedem_confirmacao():
    trocadas = AvisoEmitido("data_dia_mes_trocados", "datas", 2, True)
    avisos = regra.avisos_do_envio(
        _resultado(1, [trocadas]),
        repetido=True,
        data_referencia=date(2026, 11, 1),
        data_da_ativa=date(2026, 11, 24),
    )
    assert [a.codigo for a in avisos] == [
        "linhas_rejeitadas",
        "data_dia_mes_trocados",
        "arquivo_repetido",
        "data_referencia_anterior",
    ]
    assert avisos[0].mensagem.startswith("1 de 5 linhas") and avisos[0].linhas == 1
    assert "01/11/2026" in avisos[3].mensagem and "24/11/2026" in avisos[3].mensagem
    assert all(a.pede_confirmacao for a in avisos)


def test_sem_nada_a_confirmar_nao_ha_aviso():
    mesma_data = date(2026, 11, 24)
    assert not regra.avisos_do_envio(
        _resultado(), repetido=False, data_referencia=mesma_data, data_da_ativa=mesma_data
    )
    assert not regra.avisos_do_envio(
        _resultado(), repetido=False, data_referencia=mesma_data, data_da_ativa=None
    )


@pytest.mark.parametrize(
    ("acao", "estado"),
    [("confirmar", "concluido"), ("cancelar", "rejeitado"), ("reativar", "cancelado")],
)
def test_acao_fora_do_estado_e_conflito_que_diz_o_estado(acao, estado):
    with pytest.raises(Conflito, match="Atualize a página"):
        regra.exigir_estado(acao, estado)


def test_acao_no_estado_certo_passa():
    regra.exigir_estado("confirmar", "aguardando_confirmacao")
    regra.exigir_estado("cancelar", "aguardando_confirmacao")
    regra.exigir_estado("reativar", "concluido")


@pytest.mark.parametrize(
    ("ativa", "com_avisos", "inventario", "esperada"),
    [
        (None, False, date(2026, 11, 24), "nao_enviado"),
        (date(2026, 10, 24), False, date(2026, 11, 24), "desatualizado"),
        (date(2026, 10, 25), True, date(2026, 11, 24), "carregado_com_aviso"),
        (date(2026, 10, 25), False, date(2026, 11, 24), "carregado"),
        (date(2026, 1, 1), False, None, "carregado"),
    ],
)
def test_situacao_da_fonte(ativa, com_avisos, inventario, esperada):
    assert regra.situacao_da_fonte(ativa, com_avisos, inventario, 30) == esperada


@pytest.mark.parametrize("nome", ["inventario.CSV", "Base360.html", "painel.htm"])
def test_extensoes_aceitas(nome):
    regra.exigir_extensao(nome)


@pytest.mark.parametrize("nome", ["programa.exe", "dados.txt", "", None])
def test_outra_extensao_e_recusada(nome):
    from app.dominio.erros import RegraViolada

    with pytest.raises(RegraViolada, match=".csv"):
        regra.exigir_extensao(nome)
