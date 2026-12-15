"""Tabela de rótulos (código para texto) escrita uma linha por código."""

from __future__ import annotations


def rotulos_por_codigo(texto: str) -> dict[str, str]:
    """Monta o dicionário código para rótulo (nome de gente, frase) de linhas `codigo | texto`.

    Args:
        texto: uma linha por código, o código e o rótulo separados pela primeira barra vertical;
            o rótulo pode conter barras. Espaços nas pontas e linhas em branco não contam.
    Returns:
        Os rótulos na ordem das linhas.
    Raises:
        ValueError: linha sem código ou sem rótulo, ou código repetido.
    """
    tabela: dict[str, str] = {}
    for linha in texto.strip().splitlines():
        codigo, _, rotulo = (parte.strip() for parte in linha.partition("|"))
        if not codigo or not rotulo or codigo in tabela:
            raise ValueError(f"linha da tabela de rótulos inválida ou repetida: {linha!r}")
        tabela[codigo] = rotulo
    return tabela
