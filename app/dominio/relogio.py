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
