"""O índice da coleta: nomes de sistema que já casaram com ativos nesta importação. Sem banco.

Os arquivos de recursos (Azure) e de aplicativos (Entra ID) são lidos primeiro e guardam os
nomes **que casaram**; os de ligação e de login procuram as pontas por eles. Nome que não
casou não entra: a importação não guarda nada de linha sem correspondência.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class NoIndice(StrEnum):
    """O que o índice diz de um nome: um ativo só, vários (não casa) ou nenhum."""

    UM = "um"
    VARIOS = "varios"
    NENHUM = "nenhum"


def _normal(nome: str) -> str:
    return " ".join(nome.split()).lower()


@dataclass
class IndiceDaColeta:
    """Nome de recurso da Azure e nome de aplicativo do Entra ID → os ativos casados.

    Os nomes valem sem caixa e com os espaços juntados, dos dois lados.
    """

    recursos: dict[str, set[str]] = field(default_factory=dict)
    apps: dict[str, set[str]] = field(default_factory=dict)

    def guardar_recurso(self, nome: str, ativo_id: str) -> None:
        self.recursos.setdefault(_normal(nome), set()).add(ativo_id)

    def guardar_app(self, nome_do_app: str, ativo_id: str) -> None:
        self.apps.setdefault(_normal(nome_do_app), set()).add(ativo_id)

    @staticmethod
    def _procurar(tabela: dict[str, set[str]], nome: str) -> tuple[NoIndice, str | None]:
        ativos = tabela.get(_normal(nome))
        if not ativos:
            return NoIndice.NENHUM, None
        if len(ativos) > 1:
            return NoIndice.VARIOS, None
        return NoIndice.UM, next(iter(ativos))

    def ativo_do_recurso(self, nome: str) -> tuple[NoIndice, str | None]:
        """O ativo do recurso pelo nome; nome de recursos de ativos diferentes: VARIOS."""
        return self._procurar(self.recursos, nome)

    def ativo_do_app(self, nome_do_app: str) -> tuple[NoIndice, str | None]:
        """O ativo do aplicativo pelo nome; dois aplicativos de ativos diferentes: VARIOS."""
        return self._procurar(self.apps, nome_do_app)
