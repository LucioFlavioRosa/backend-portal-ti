"""O índice da coleta: nomes de sistema que já casaram com ativos nesta importação. Sem banco.

Os arquivos de recursos (Azure) e de aplicativos (Entra ID) são lidos primeiro e guardam os
nomes **que casaram**; os de ligação e de login procuram as pontas por eles. Nome que não
casou não entra: a importação não guarda nada de linha sem correspondência. O que só casa por
sugestão fica à parte, com os identificadores que esperam a sugestão (envio único).
"""

from __future__ import annotations

from collections.abc import Iterable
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
    #: Nome → os conjuntos de identificadores (`tipo:valor normalizado`) de cada recurso ou
    #: aplicativo que só casa por sugestão: a ponta que o cita espera a sugestão.
    recursos_pendentes: dict[str, list[frozenset[str]]] = field(default_factory=dict)
    apps_pendentes: dict[str, list[frozenset[str]]] = field(default_factory=dict)
    _distintos: dict[tuple[bool, str], list[frozenset[str]]] = field(
        default_factory=dict, init=False, repr=False
    )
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

    def guardar_pendente(self, *, app: bool, nome: str, chaves: Iterable[str]) -> None:
        """Guarda o recurso ou aplicativo que espera a sugestão (pendente, índice, guardar).

        Args:
            app: aplicativo do Entra ID (nome = resumo do nome); falso, recurso da Azure.
            chaves: os identificadores dele que esperam a sugestão (`tipo:valor normalizado`).
        """
        tabela = self.apps_pendentes if app else self.recursos_pendentes
        tabela.setdefault(nome_comparavel(nome), []).append(frozenset(chaves))
        self._distintos.pop((app, nome_comparavel(nome)), None)

    def pendentes(self, *, app: bool, nome: str) -> list[frozenset[str]]:
        """Os identificadores de cada pendente distinto com o nome (pendentes, procurar, chaves).

        Os que se tocam já vêm juntos (`pendentes_distintos`), calculados uma vez por nome.

        Args:
            app: procurar entre os aplicativos; falso, entre os recursos.
        """
        chave = (app, nome_comparavel(nome))
        if chave not in self._distintos:
            tabela = self.apps_pendentes if app else self.recursos_pendentes
            self._distintos[chave] = pendentes_distintos(tabela.get(chave[1], ()))
        return self._distintos[chave]


def pendentes_distintos(conjuntos: Iterable[frozenset[str]]) -> list[frozenset[str]]:
    """Junta os conjuntos de identificadores que se tocam (juntar, agrupar, unir, distinguir).

    Dois conjuntos com um identificador em comum são o mesmo recurso ou aplicativo (o mesmo
    recurso em dois arquivos, ou dois com a mesma sugestão); sem nada em comum, são distintos, e
    a ponta que cita os dois não escolhe um (compartilhada), como no nome de dois ativos casados.
    Cada identificador aponta para o seu grupo: o custo cresce com o total de identificadores.

    Returns:
        Um conjunto por recurso ou aplicativo distinto, na ordem em que apareceu.
    """
    pai: dict[str, str] = {}

    def raiz(x: str) -> str:
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    for c in conjuntos:
        primeiro = None
        for k in c:
            pai.setdefault(k, k)
            if primeiro is None:
                primeiro = raiz(k)
            else:
                pai[raiz(k)] = primeiro
                primeiro = raiz(primeiro)
    grupos: dict[str, set[str]] = {}
    for k in pai:
        grupos.setdefault(raiz(k), set()).add(k)
    return [frozenset(g) for g in grupos.values()]