"""Relatório das pessoas a conferir: sem e-mail ou com vários nomes, com os ativos e os campos.

Só lê, numa transação somente leitura. Nada é apagado, separado ou ganha e-mail: o
superusuário resolve cada linha à mão.

    python -m app.comandos.relatorio_de_pessoas
"""

from __future__ import annotations

import argparse

from sqlalchemy import text

from app.banco.sessao import obter_fabrica_de_sessao
from app.casos_de_uso.relatorio_de_pessoas import LinhaDoRelatorio, relatorio

__all__ = ["LinhaDoRelatorio", "main"]


def main(argumentos: list[str] | None = None) -> None:
    """Imprime o relatório das pessoas a conferir em CSV com ponto e vírgula (C.3, pessoas)."""
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argumentos)
    with obter_fabrica_de_sessao()() as sessao:
        sessao.execute(text("set transaction read only"))
        linhas = relatorio(sessao)
        sessao.rollback()
    print("pessoa;e-mail;ativo;campo;o que conferir")  # noqa: T201
    for x in linhas:
        print(f"{x.pessoa};{x.email or ''};{x.ativo or ''};{x.campo or ''};{x.situacao}")  # noqa: T201
    print()  # noqa: T201
    print(f"Pessoas a conferir: {len(linhas)}")  # noqa: T201


if __name__ == "__main__":
    main()
