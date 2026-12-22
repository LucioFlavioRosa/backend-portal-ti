"""O leitor de uma linha da varredura bruta (linha rejeitada, ordem). Sem banco.

Os leitores da Azure e do Entra ID só dizem o que uma linha vira; a linha que não serve
(`RegraViolada`) conta como rejeitada, sem repetir o valor.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    Elo,
    LinhaIgnorada,
    ignorada,
)

Achados = Callable[[Mapping[str, str]], Iterable[Achado | Contagem | Elo]]


@dataclass(frozen=True)
class LeitorPorLinha:
    """Um leitor do encaixe da 1A feito de uma função por linha.

    Args:
        achados: o que a linha vira; levanta `RegraViolada` quando ela não serve.
        depois_de: os tipos de arquivo da mesma importação que precisam estar lidos antes
            (as pontas casam pelo que eles casaram).
    """

    tipo: str
    grupos: frozenset[str]
    achados: Achados
    depois_de: frozenset[str] = frozenset()

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem | Elo]:
        """Os achados da linha (leitura, resultado); a que não serve vira rejeitada.

        A que o leitor descarta de propósito (`LinhaIgnorada`) vira ignorada, com o motivo.
        """
        try:
            return list(self.achados(linha))
        except LinhaIgnorada as linha_ignorada:
            return [ignorada(linha_ignorada.motivo)]
        except RegraViolada:
            return [REJEITADA]
