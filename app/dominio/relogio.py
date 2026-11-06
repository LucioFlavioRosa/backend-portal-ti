"""A data de hoje. Selo, suporte e exceção recebem um relógio: assim dá para testar o vencimento."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol


class Relogio(Protocol):
    def hoje(self) -> date: ...


class RelogioDoSistema:
    def hoje(self) -> date:
        return datetime.now(UTC).date()


@dataclass(frozen=True)
class RelogioFixo:
    data: date

    def hoje(self) -> date:
        return self.data


def somar_meses(dia: date, meses: int) -> date:
    """Dia que não existe no mês de destino vira 28: o prazo nunca passa do combinado."""
    ano = dia.year + (dia.month - 1 + meses) // 12
    mes = (dia.month - 1 + meses) % 12 + 1
    try:
        return dia.replace(year=ano, month=mes)
    except ValueError:
        return dia.replace(year=ano, month=mes, day=28)