"""Uso medido do ativo (varreduras na plataforma, V3). Sem banco.

Medição com data e origem, não opinião: não passa pelo "confirmar" do V2 e não entra em
completude nem em pendência. A mais recente vale.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.dominio.erros import RegraViolada
from app.dominio.varredura import ORIGEM as ORIGEM_DA_VARREDURA
from app.dominio.varredura import conferir_fonte

#: A partir daqui a ficha mostra "medição antiga"; não há outra consequência.
DIAS_DA_MEDICAO_ANTIGA = 180
#: Só a medição até aqui abre a divergência `uso-situacao`.
DIAS_PARA_DIVERGIR = 120
#: As contagens são `int` no banco (32 bits).
MAIOR_CONTAGEM = 2_147_483_647

INCOERENTE = "Ele teve acessos nos últimos 30 dias, então não está sem uso há 90 dias."
NO_FUTURO = "A data da medição não pode estar no futuro."


@dataclass(frozen=True)
class Medicao:
    pessoas_que_usam: int | None
    acessos_30d: int | None
    sem_uso_90d: bool
    medido_em: date
    origem: str  # declarada ou varredura
    fonte: str | None = None


def conferir(m: Medicao, hoje: date) -> None:
    if m.sem_uso_90d and (m.acessos_30d or 0) > 0:
        raise RegraViolada(INCOERENTE)
    if m.medido_em > hoje:
        raise RegraViolada(NO_FUTURO)


def vale_a_nova(atual: Medicao | None, nova: Medicao) -> bool:
    """A pessoa sempre grava a sua; a varredura só substitui o que é mais velho que ela."""
    if atual is None or nova.origem == "declarada":
        return True
    return nova.medido_em > atual.medido_em


ACESSOS_NEGATIVOS = "A contagem de acessos da fonte não pode ser negativa."


class SituacaoDoUso(StrEnum):
    """Se o ativo foi usado nos últimos 90 dias, pelas fontes da varredura (sim, não, sem info)."""

    SIM = "sim"
    NAO = "nao"
    SEM_INFORMACAO = "sem_informacao"


@dataclass(frozen=True)
class UsoDaFonte:
    """O que uma fonte da varredura mediu no ativo (Entra, Azure, Databricks, Illumio).

    Args:
        com_atividade_90d: a coleta mostrou atividade nos 90 dias antes dela.
        acessos: a contagem da própria fonte (acessos, execuções, logins, fluxos), ou None.
        coletado_em: a data da coleta, não a da importação.
        janela_de_30_dias: o arquivo cobre só 30 dias (App Insights, logins do Entra em 30
            dias): prova a atividade, mas a falta dela não é gravada.
    """

    fonte: str
    com_atividade_90d: bool
    acessos: int | None
    coletado_em: date
    janela_de_30_dias: bool = False


def grava_a_coleta(u: UsoDaFonte) -> bool:
    """Diz se a coleta entra no uso por fonte (janela curta, 30 dias não provam 90, sem uso)."""
    return u.com_atividade_90d or not u.janela_de_30_dias


def conferir_da_fonte(u: UsoDaFonte, hoje: date) -> None:
    """Confere a coleta da fonte (fonte da lista, contagem não negativa, data não futura).

    Raises:
        RegraViolada: com a frase do que corrigir.
    """
    conferir_fonte(u.fonte)
    if u.acessos is not None and u.acessos < 0:
        raise RegraViolada(ACESSOS_NEGATIVOS)
    if u.coletado_em > hoje:
        raise RegraViolada(NO_FUTURO)


def vale_a_coleta(atual: UsoDaFonte | None, nova: UsoDaFonte) -> bool:
    """Diz se a coleta substitui a gravada da fonte (mais nova, ou do mesmo dia e diferente)."""
    if atual is None:
        return True
    return nova != atual and nova.coletado_em >= atual.coletado_em


def situacao_do_uso(
    por_fonte: Iterable[UsoDaFonte], fontes_que_cobrem: Collection[str]
) -> SituacaoDoUso:
    """Combina as fontes no uso em 90 dias (sim, não, sem informação, usado, uso combinado).

    Sim se alguma mostra atividade; não só se todas as que cobrem a negam.

    Args:
        fontes_que_cobrem: as plataformas de que o ativo tem identificador técnico.
    Returns:
        Sem informação quando nenhuma fonte cobre ou alguma que cobre ainda não tem coleta.
    """
    medidas = {u.fonte: u for u in por_fonte}
    if any(u.com_atividade_90d for u in medidas.values()):
        return SituacaoDoUso.SIM
    if fontes_que_cobrem and all(f in medidas for f in fontes_que_cobrem):
        return SituacaoDoUso.NAO
    return SituacaoDoUso.SEM_INFORMACAO


def _mais_recente(medidas: Iterable[UsoDaFonte]) -> UsoDaFonte:
    return max(medidas, key=lambda u: (u.coletado_em, u.fonte))


def medicao_combinada(
    por_fonte: Iterable[UsoDaFonte], fontes_que_cobrem: Collection[str]
) -> Medicao | None:
    """A medição do uso que a combinação das fontes sustenta (derivado com origem varredura).

    Returns:
        Com uso: a fonte mais recente que mostrou atividade. Sem uso: a mais recente das que
        cobrem. Sem informação: None, e a medição gravada não muda.
    """
    medidas = list(por_fonte)
    situacao = situacao_do_uso(medidas, fontes_que_cobrem)
    if situacao is SituacaoDoUso.SEM_INFORMACAO:
        return None
    if situacao is SituacaoDoUso.SIM:
        base = _mais_recente(u for u in medidas if u.com_atividade_90d)
    else:
        base = _mais_recente(u for u in medidas if u.fonte in fontes_que_cobrem)
    return Medicao(
        pessoas_que_usam=None,
        acessos_30d=None,
        sem_uso_90d=situacao is SituacaoDoUso.NAO,
        medido_em=base.coletado_em,
        origem=ORIGEM_DA_VARREDURA,
        fonte=base.fonte,
    )


def vale_a_combinada(
    atual: Medicao | None, nova: Medicao, *, atual_veio_das_fontes: bool = False
) -> bool:
    """Diz se a combinação das fontes regrava a medição (recombinar, substituir, uso derivado).

    A declarada só cede à combinação mais nova que ela. A da varredura que a própria
    combinação gravou é substituída sempre: a coleta de outra fonte pode corrigi-la mesmo sendo
    mais velha. A da varredura que veio por outro caminho só cede à mesma data ou mais nova.

    Args:
        atual_veio_das_fontes: a medição gravada é de uma coleta que está no uso por fonte.
    """
    if atual is None:
        return True
    if atual.origem != ORIGEM_DA_VARREDURA:
        return vale_a_nova(atual, nova)
    return atual_veio_das_fontes or nova.medido_em >= atual.medido_em


def antiga(medido_em: date, hoje: date) -> bool:
    return (hoje - medido_em).days > DIAS_DA_MEDICAO_ANTIGA


def recente_para_divergir(medido_em: date, hoje: date) -> bool:
    return (hoje - medido_em).days <= DIAS_PARA_DIVERGIR
