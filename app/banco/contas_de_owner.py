"""Quais contas podem ser Owner de ativo, em SQL: a régua única da lista, da sugestão e da
atribuição."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Papel, Usuario
from app.dominio.politica import BANDEIRA_QUE_DA_O_PERFIL_OWNER
from app.dominio.relogio import RelogioDoSistema


def conta_em_vigor(hoje: date | None = None) -> ColumnElement[bool]:
    """A conta ativa cujo acesso vale hoje (vigente, não vencida, não desativada).

    Args:
        hoje: o dia de referência; o acesso vale até o dia de `acesso_expira_em`, inclusive.
    """
    dia = hoje or RelogioDoSistema().hoje()
    return and_(
        Usuario.ativo.is_(True),
        or_(Usuario.acesso_expira_em.is_(None), Usuario.acesso_expira_em >= dia),
    )


def com_perfil_de_owner() -> ColumnElement[bool]:
    """A conta cujo perfil ativo tem a bandeira do Owner (perfil Owner ou Superusuário)."""
    return exists().where(
        Papel.id == Usuario.papel_id,
        Papel.ativo.is_(True),
        getattr(Papel, BANDEIRA_QUE_DA_O_PERFIL_OWNER).is_(True),
    )


def pode_ser_owner(hoje: date | None = None) -> ColumnElement[bool]:
    """A conta que pode ser Owner de ativo (perfil Owner, conta em vigor, dono, elegível).

    Conta ativa, acesso não vencido e perfil ativo com a bandeira do Owner. Vale para
    `Usuario` na consulta; não precisa de junção com `Papel`.
    """
    return and_(conta_em_vigor(hoje), com_perfil_de_owner())


def a_conta_pode_ser_owner(sessao: Session, conta_id: UUID | None) -> bool:
    """Diz se esta conta pode ser Owner de ativo agora (perfil Owner, em vigor, elegível).

    Args:
        conta_id: o id da conta; nulo (pessoa sem conta) não pode.
    """
    if conta_id is None:
        return False
    return bool(sessao.scalar(select(Usuario.id).where(Usuario.id == conta_id, pode_ser_owner())))
