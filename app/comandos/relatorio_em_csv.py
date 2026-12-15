"""Impressão comum dos relatórios de conferência em CSV com ponto e vírgula."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.banco.sessao import obter_fabrica_de_sessao


def imprimir_relatorio[L](
    descricao: str,
    argumentos: list[str] | None,
    ler: Callable[[Session], Sequence[L]],
    cabecalho: str,
    formatar: Callable[[L], str],
    total: str,
) -> None:
    """Imprime um relatório de conferência em CSV com ponto e vírgula (linhas, total, leitura).

    Só lê, numa transação somente leitura: nada é gravado.

    Args:
        descricao: a primeira linha da ajuda do comando.
        argumentos: os argumentos da linha de comando; nulo lê `sys.argv`.
        ler: devolve as linhas do relatório, com a sessão aberta.
        cabecalho: a primeira linha do CSV.
        formatar: a linha do CSV de cada item.
        total: o texto antes da contagem final, como "Líderes a conferir".
    """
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