"""As contas com o perfil Owner, como sugestão de Owner de ativo (atalho; qualquer pessoa vale)."""

from __future__ import annotations

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.banco.contas_de_owner import pode_ser_owner
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.esquemas.organizacao import OwnerDisponivel


def _pessoas_dos_owners() -> Select:
    """A pessoa, o nome e o e-mail da conta que pode ser Owner (`pode_ser_owner`)."""
    return (
        select(Pessoa.id, Pessoa.nome, Usuario.email)
        .join(Usuario, Usuario.id == Pessoa.usuario_id)
        .where(pode_ser_owner())
    )


def listar_owners(sessao: Session) -> list[OwnerDisponivel]:
    """Lista quem pode ser Owner de ativo (owners, perfil Owner, superusuários, escolher dono).

    Os usuários ativos, com acesso em vigor e o perfil Owner ou Superusuário, pela pessoa
    ligada à conta; o e-mail é o da conta. A pessoa se liga ao entrar e ao receber o perfil.

    Returns:
        As pessoas, em ordem de nome.
    """
    linhas = sessao.execute(_pessoas_dos_owners().order_by(Pessoa.nome, Pessoa.id)).all()
    return [OwnerDisponivel(pessoa_id=i, nome=n, email=e) for i, n, e in linhas]
