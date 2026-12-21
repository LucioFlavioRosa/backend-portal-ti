"""O índice da coleta: nomes de sistema que já casaram com ativos nesta importação. Sem banco.

Os arquivos de recursos (Azure) e de aplicativos (Entra ID) são lidos primeiro e guardam os
nomes **que casaram**; os de ligação e de login procuram as pontas por eles. Nome que não
casou não entra: a importação não guarda nada de linha sem correspondência.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from app.dominio.leitores.campos_da_linha import nome_comparavel


class NoIndice(StrEnum):
    """O que o índice diz de um nome (achado, resposta, procura): um ativo, vários, nenhum."""

    UM = "um"
    VARIOS = "varios"
    NENHUM = "nenhum"


@dataclass
class IndiceDaColeta:
    """Nome de recurso da Azure e nome de aplicativo do Entra ID → os ativos casados.

    Os nomes valem sem caixa e com os espaços juntados, dos dois lados.
    """

    recursos: dict[str, set[str]] = field(default_factory=dict)
    apps: dict[str, set[str]] = field(default_factory=dict)

    def guardar_recurso(self, nome: str, ativo_id: str) -> None:
        """Guarda o recurso casado (nome, ativo) para as ligações o acharem."""
        self.recursos.setdefault(nome_comparavel(nome), set()).add(ativo_id)

    def guardar_app(self, nome_do_app: str, ativo_id: str) -> None:
        """Guarda o aplicativo casado (nome, ativo) para os logins por nome."""
        self.apps.setdefault(nome_comparavel(nome_do_app), set()).add(ativo_id)

    @staticmethod
    def _procurar(tabela: dict[str, set[str]], nome: str) -> tuple[NoIndice, str | None]:
        ativos = tabela.get(nome_comparavel(nome))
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
