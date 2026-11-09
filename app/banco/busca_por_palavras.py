"""A comparação sem acento no banco, para a busca por palavras do domínio.

A extensão `unaccent` não está liberada na infra: o `translate` cobre os acentos do
português. Ele vem antes do `lower`, que com collation C não baixa letra acentuada.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import ColumnElement, Text, and_, cast, func, or_

_COM_ACENTO = "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑáàâãäéèêëíìîïóòôõöúùûüçñ"
_SEM_ACENTO = "AAAAAEEEEIIIIOOOOOUUUUCNaaaaaeeeeiiiiooooouuuucn"


def _sem_acento(coluna: ColumnElement) -> ColumnElement:
    return func.lower(func.translate(cast(coluna, Text), _COM_ACENTO, _SEM_ACENTO))


def _literal(palavra: str) -> str:
    """O que a pessoa digita é texto: `%` e `_` não viram curinga."""
    return "%" + palavra.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def contem_todas(colunas: Sequence[ColumnElement], palavras: Sequence[str]) -> ColumnElement:
    """Cada palavra aparece em alguma das colunas. As palavras já vêm sem acento e minúsculas."""
    return and_(
        *(or_(*(_sem_acento(c).like(_literal(p), escape="\\") for c in colunas)) for p in palavras)
    )
