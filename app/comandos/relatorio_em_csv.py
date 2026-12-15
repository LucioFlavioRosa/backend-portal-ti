"""Impressão comum dos relatórios de conferência em CSV com ponto e vírgula."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.banco.sessao import obter_fabrica_de_sessao


def comando_de_relatorio[L](
    descricao: str,
    ler: Callable[[Session], Sequence[L]],
    cabecalho: str,
    formatar: Callable[[L], str],
    total: str,
) -> Callable[[list[str] | None], None]:
    """Monta o `main` de um relatório de conferência em CSV com ponto e vírgula (comando, linhas).

    O comando só lê, numa transação somente leitura: nada é gravado.

    Args:
        descricao: a primeira linha da ajuda do comando.
        ler: devolve as linhas do relatório, com a sessão aberta.
        cabecalho: a primeira linha do CSV.
        formatar: a linha do CSV de cada item.
        total: o texto antes da contagem final, como "Líderes a conferir".
    Returns:
        A função `main(argumentos)` do comando.
    """

    def main(argumentos: list[str] | None = None) -> None:
        argparse.ArgumentParser(description=descricao).parse_args(argumentos)
        with obter_fabrica_de_sessao()() as sessao:
            sessao.execute(text("set transaction read only"))
            linhas = ler(sessao)
            sessao.rollback()
        print(cabecalho)  # noqa: T201
        for x in linhas:
            print(formatar(x))  # noqa: T201
        print()  # noqa: T201
        print(f"{total}: {len(linhas)}")  # noqa: T201

    return main