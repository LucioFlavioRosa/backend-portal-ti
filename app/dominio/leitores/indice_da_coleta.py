"""O índice da coleta: nomes de sistema que já casaram com ativos nesta importação. Sem banco.

Os arquivos de recursos (Azure) e de aplicativos (Entra ID) são lidos primeiro e guardam aqui
os nomes **que casaram**; os de ligação e de login procuram as pontas por eles. Nome que não
casou não entra: a importação não guarda nada de linha sem correspondência.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class Achado(StrEnum):
    """O que o índice diz de um nome: um ativo só, vários (não casa) ou nenhum."""

    UM = "um"
    VARIOS = "varios"
    NENHUM = "nenhum"


@dataclass
class IndiceDaColeta:
    """Nome de recurso da Azure e nome de aplicativo do Entra ID → os ativos casados."""

    recursos: dict[str, set[str]] = field(default_factory=dict)
    apps: dict[str, set[str]] = field(default_factory=dict)

    def guardar_recurso(self, nome: str, ativo_id: str) -> None:
        """Guarda o recurso casado pelo nome (minúsculas), para as ligações o acharem."""
        self.recursos.setdefault(nome.strip().lower(), set()).add(str(ativo_id))

    def guardar_app(self, nome_do_app: str, ativo_id: str) -> None:
        """Guarda o aplicativo casado pelo nome normalizado, para os logins por nome."""
        self.apps.setdefault(nome_do_app, set()).add(str(ativo_id))

    @staticmethod
    def _procurar(
        tabela: Mapping[str, set[str]], nomes: Iterable[str]
    ) -> tuple[Achado, str | None]:
        for nome in nomes:
            ativos = tabela.get(nome)
            if ativos:
                if len(ativos) > 1:
                    return Achado.VARIOS, None
                return Achado.UM, next(iter(ativos))
        return Achado.NENHUM, None

    def ativo_do_recurso(self, nomes: Iterable[str]) -> tuple[Achado, str | None]:
        """O ativo da primeira forma do nome que estiver no índice (nome exato, depois o curto).

        Returns:
            (UM, ativo), (VARIOS, None) quando o nome é de mais de um ativo, ou (NENHUM, None).
        """
        return self._procurar(self.recursos, nomes)

    def ativo_do_app(self, nome_do_app: str) -> tuple[Achado, str | None]:
        """O ativo do aplicativo pelo nome; dois aplicativos de ativos diferentes: VARIOS."""
        return self._procurar(self.apps, (nome_do_app,))

    def juntar(self, outro: IndiceDaColeta) -> None:
        for nome, ativos in outro.recursos.items():
            self.recursos.setdefault(nome, set()).update(ativos)
        for nome, ativos in outro.apps.items():
            self.apps.setdefault(nome, set()).update(ativos)

    def como_dict(self) -> dict:
        return {
            "recursos": {n: sorted(a) for n, a in self.recursos.items()},
            "apps": {n: sorted(a) for n, a in self.apps.items()},
        }

    @classmethod
    def de_dict(cls, dados: Mapping) -> IndiceDaColeta:
        return cls(
            recursos={n: set(a) for n, a in dados.get("recursos", {}).items()},
            apps={n: set(a) for n, a in dados.get("apps", {}).items()},
        )
