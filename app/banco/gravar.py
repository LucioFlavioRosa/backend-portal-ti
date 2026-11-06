"""Gravar traduzindo colisão de índice único em mensagem de gente.

A inserção ou a alteração precisa acontecer DENTRO do savepoint. Um `flush` que falha
marca a sessão inteira para rollback, e o `begin_nested` descarrega o que estiver
pendente antes de abrir o savepoint: com a mudança feita antes dele, a colisão escapa
e o comando seguinte estoura `PendingRollbackError`.

`ao_colidir` é a frase que a pessoa lê; o banco diria "duplicate key value".
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dominio.erros import Conflito


def inserir[T](sessao: Session, registro: T, *, ao_colidir: str) -> T:
    return _no_savepoint(sessao, lambda: sessao.add(registro), registro, ao_colidir)


def alterar[T](sessao: Session, registro: T, mudanca: Callable[[], None], *, ao_colidir: str) -> T:
    return _no_savepoint(sessao, mudanca, registro, ao_colidir)


def _no_savepoint[T](
    sessao: Session, mudanca: Callable[[], None], registro: T, ao_colidir: str
) -> T:
    try:
        with sessao.begin_nested():
            mudanca()
            sessao.flush()
    except IntegrityError as erro:
        raise Conflito(ao_colidir) from erro
    return registro
