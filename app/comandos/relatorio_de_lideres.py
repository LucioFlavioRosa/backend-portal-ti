"""Relatório dos líderes da torre a conferir depois da 0048: pessoa criada, nome ambíguo.

Só lê, numa transação somente leitura. Uma linha por líder que precisa de alguém: a pessoa
que a 0048 criou sem e-mail, o nome com mais de uma pessoa, o líder sem pessoa e a torre que
ainda só tem o texto antigo.

    python -m app.comandos.relatorio_de_lideres
"""

from __future__ import annotations

import argparse

from sqlalchemy import text

from app.banco.sessao import obter_fabrica_de_sessao
from app.casos_de_uso.relatorio_de_lideres import relatorio


def main(argumentos: list[str] | None = None) -> None:
    """Imprime o relatório dos líderes da torre em CSV com ponto e vírgula (conferência, 0048)."""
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
