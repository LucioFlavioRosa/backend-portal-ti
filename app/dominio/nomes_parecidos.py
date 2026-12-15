"""Nome parecido de ativo, por trigramas (nome quase igual, duplicado provável, semelhança).

A semelhança é a do operador `%` da extensão `pg_trgm` do Postgres: o conjunto de trigramas de
cada nome, comparado por interseção sobre união, com o mesmo corte. Está aqui, e não no banco,
porque a extensão não está liberada em todo servidor onde o portal roda.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

#: O corte padrão do `pg_trgm` (`pg_trgm.similarity_threshold`).
LIMIAR_DE_SEMELHANCA = 0.3

#: Palavra é uma sequência de letras e dígitos (sublinhado separa), como no `pg_trgm`.
_PALAVRA = re.compile(r"[^\W_]+")


def trigramas(texto: str) -> frozenset[str]:
    """Trigramas do texto (3 letras seguidas), com cada palavra cercada de espaços.

    Minúsculas, e cada palavra com dois espaços antes e um depois: o começo e o fim da
    palavra pesam na comparação, como no `pg_trgm`.

    Args:
        texto: o nome como a pessoa o digitou.
    Returns:
        Os trigramas distintos; vazio se não há letra nem dígito.
    """
    achados: set[str] = set()
    for palavra in _PALAVRA.findall(texto.lower()):
        cercada = f"  {palavra} "
        achados.update(cercada[i : i + 3] for i in range(len(cercada) - 2))
    return frozenset(achados)


def semelhanca(a: frozenset[str], b: frozenset[str]) -> float:
    """Quanto dois nomes se parecem, de 0 (nada em comum) a 1 (os mesmos trigramas).

    Args:
        a: os trigramas de um nome (`trigramas`).
        b: os trigramas do outro.
    """
    uniao = len(a | b)
    return len(a & b) / uniao if uniao else 0.0


def parecidos_com[T](
    nome: str,
    candidatos: Iterable[T],
    *,
    nome_de: Callable[[T], str],
    teto: int,
) -> list[T]:
    """Os candidatos de nome parecido com o dado, do mais ao menos parecido (similares).

    Args:
        nome: o nome que se confere.
        candidatos: quem pode ser o parecido (ativos já cadastrados).
        nome_de: tira de cada candidato o nome a comparar.
        teto: quantos devolver, no máximo.
    Returns:
        Os que passam do corte `LIMIAR_DE_SEMELHANCA`; empate fica na ordem de entrada.
    """
    do_nome = trigramas(nome)
    pontuados = [(semelhanca(do_nome, trigramas(nome_de(c))), c) for c in candidatos]
    passam = [(nota, c) for nota, c in pontuados if nota >= LIMIAR_DE_SEMELHANCA]
    passam.sort(key=lambda par: par[0], reverse=True)
    return [c for _, c in passam[:teto]]
