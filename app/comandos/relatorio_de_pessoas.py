"""Relatório das pessoas a conferir: sem e-mail ou com vários nomes, com os ativos e os campos.

Só lê, numa transação somente leitura. Nada é apagado, separado ou ganha e-mail: o
superusuário resolve cada linha à mão.

    python -m app.comandos.relatorio_de_pessoas
"""

from __future__ import annotations

from app.casos_de_uso.relatorio_de_pessoas import LinhaDoRelatorio, relatorio
from app.comandos.relatorio_em_csv import imprimir_relatorio

__all__ = ["LinhaDoRelatorio", "main"]


def main(argumentos: list[str] | None = None) -> None:
    """Imprime o relatório das pessoas a conferir em CSV com ponto e vírgula (C.3, pessoas)."""
    imprimir_relatorio(
        __doc__.splitlines()[0],
        argumentos,
        relatorio,
        "pessoa;e-mail;ativo;campo;o que conferir",
        lambda x: f"{x.pessoa};{x.email or ''};{x.ativo or ''};{x.campo or ''};{x.situacao}",
        "Pessoas a conferir",
    )


if __name__ == "__main__":
    main()