"""Relatório dos líderes da torre a conferir depois da 0051: pessoa sem e-mail, nome ambíguo.

Só lê, numa transação somente leitura. Uma linha por líder em vigor que precisa de alguém:
a pessoa sem e-mail (a 0051 cria assim), o nome com mais de uma pessoa e o líder sem pessoa.

    python -m app.comandos.relatorio_de_lideres
"""

from __future__ import annotations

import argparse

from sqlalchemy import text

from app.banco.sessao import obter_fabrica_de_sessao
from app.casos_de_uso.relatorio_de_lideres import relatorio


def main(argumentos: list[str] | None = None) -> None:
    """Imprime o relatório dos líderes da torre em CSV com ponto e vírgula (conferência, 0051)."""
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argumentos)
    with obter_fabrica_de_sessao()() as sessao:
        sessao.execute(text("set transaction read only"))
        linhas = relatorio(sessao)
        sessao.rollback()
    print("torre;líder;o que fazer")  # noqa: T201
    for x in linhas:
        print(f"{x.torre};{x.lider};{x.situacao}")  # noqa: T201
    print()  # noqa: T201
    print(f"Líderes a conferir: {len(linhas)}")  # noqa: T201


if __name__ == "__main__":
    main()
