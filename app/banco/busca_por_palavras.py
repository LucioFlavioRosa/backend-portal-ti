"""A comparação sem acento no banco, com o mesmo mapa da regra do domínio.

`normalize(..., NFC)` junta o acento combinante à letra antes do `translate`, e o
`translate` vem antes do `lower`, que com collation C não baixa letra acentuada.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import ColumnElement, Text, and_, cast, func, literal_column, or_

from app.dominio.busca_por_palavras import COM_ACENTO, SEM_ACENTO


def _sem_acento(coluna: ColumnElement) -> ColumnElement:
    composto = func.normalize(cast(coluna, Text), literal_column("NFC"))
    return func.lower(func.translate(composto, COM_ACENTO, SEM_ACENTO))


def trecho_literal(palavra: str) -> str:
    """Monta o padrão de `like` que acha o trecho como texto (busca, curinga, escape, contém).

    `%`, `_` e a barra invertida não viram curinga; o escape é a barra invertida, o padrão
    do Postgres.
    """
    return "%" + palavra.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def igual_sem_acento(coluna: ColumnElement, palavras: Sequence[str]) -> ColumnElement:
    """O nome inteiro igual, sem acento, caixa nem espaço repetido. Palavras como do domínio."""
    sem_espaco_repetido = func.regexp_replace(func.btrim(_sem_acento(coluna)), r"\s+", " ", "g")
    return sem_espaco_repetido == " ".join(palavras)


def contem_todas(colunas: Sequence[ColumnElement], palavras: Sequence[str]) -> ColumnElement:
    """Cada palavra aparece em alguma das colunas. As palavras já vêm sem acento e minúsculas."""
    return and_(
        *(
            or_(*(_sem_acento(c).like(trecho_literal(p), escape="\\") for c in colunas))
            for p in palavras
        )
    )
