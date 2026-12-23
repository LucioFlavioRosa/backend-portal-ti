"""A fila da plataforma da varredura: quem a marca e quem grava os detalhes não se cruzam.

Quem marca religa os detalhes já gravados e depois carimba os ativos; quem grava detalhes trava
o ativo e depois troca os detalhes. Na ordem contrária, as duas transações esperariam uma pela
outra. Por isso todos entram na fila antes de travar qualquer ativo.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

#: O tipo de identificador que marca a plataforma da varredura (migration 0070).
TIPO_DA_PLATAFORMA = "plataforma_da_varredura"


def travar_a_plataforma(sessao: Session, *, para_marcar: bool) -> None:
    """Põe na fila da plataforma da varredura até o commit (trava, marca, concorrência).

    Quem marca trava sozinho, antes de travar qualquer ativo: duas marcas ao mesmo tempo
    achariam, cada uma, uma plataforma só, e a importação que lesse a plataforma antes da marca
    gravaria os detalhes sem ela. Quem grava os detalhes trava junto com os outros que gravam.
    Na mesma transação, travar de novo não espera.

    Args:
        para_marcar: True para quem põe a marca (exclusiva); False para quem grava os detalhes.
    """
    trava = func.pg_advisory_xact_lock if para_marcar else func.pg_advisory_xact_lock_shared
    sessao.execute(select(trava(func.hashtext(TIPO_DA_PLATAFORMA))))
