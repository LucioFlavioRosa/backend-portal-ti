"""Uso medido do ativo (varreduras na plataforma, V3). Sem banco.

Medição com data e origem, não opinião: não passa pelo "confirmar" do V2 e não entra em
completude nem em pendência. A mais recente vale.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.dominio.erros import RegraViolada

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


def antiga(medido_em: date, hoje: date) -> bool:
    return (hoje - medido_em).days > DIAS_DA_MEDICAO_ANTIGA


def recente_para_divergir(medido_em: date, hoje: date) -> bool:
    return (hoje - medido_em).days <= DIAS_PARA_DIVERGIR
