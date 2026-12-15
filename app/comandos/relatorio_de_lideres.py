"""Relatório dos líderes da torre a conferir depois da 0051: pessoa sem e-mail, nome ambíguo.

Só lê, numa transação somente leitura. Uma linha por líder em vigor que precisa de alguém:
a pessoa sem e-mail (a 0051 cria assim), o nome com mais de uma pessoa e o líder sem pessoa.

    python -m app.comandos.relatorio_de_lideres
"""

from __future__ import annotations

from app.casos_de_uso.relatorio_de_lideres import relatorio
from app.comandos.relatorio_em_csv import imprimir_relatorio


def main(argumentos: list[str] | None = None) -> None:
    """Imprime o relatório dos líderes da torre em CSV com ponto e vírgula (conferência, 0051)."""
    imprimir_relatorio(
        __doc__.splitlines()[0],
        argumentos,
        relatorio,
        "torre;líder;o que fazer",
        lambda x: f"{x.torre};{x.lider};{x.situacao}",
        "Líderes a conferir",
    )


if __name__ == "__main__":
    main()