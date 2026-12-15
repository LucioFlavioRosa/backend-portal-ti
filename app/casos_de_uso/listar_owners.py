"""Quem pode ser o Owner de um ativo: as pessoas ligadas a contas com o perfil Owner."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.banco.contas_de_owner import pode_ser_owner
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.erros import RegraViolada
from app.esquemas.organizacao import OwnerDisponivel

OWNER_FORA_DA_LISTA = (
    "Escolha o Owner na lista de usuários com perfil Owner. "
    "Quem não está nela pede o perfil Owner a um superusuário."
)
OWNER_POR_NOME = (
    "O Owner não se informa por nome e e-mail: escolha-o na lista de usuários com perfil "
    "Owner. Quem ainda não está nela pede o perfil a um superusuário."
)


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


def exigir_owner_escolhido(
    sessao: Session,
    pessoa_id: UUID | None,
    informado: object | None = None,
    *,
    nulo_vale: bool = False,
) -> None:
    """Recusa o Owner fora da lista de Owners ou por nome (validar dono, owner_id, perfil Owner).

    Args:
        pessoa_id: o `owner_id` escolhido.
        informado: o `owner_informado` (nome e e-mail); qualquer valor é recusado.
        nulo_vale: sem `pessoa_id`, não há o que conferir (o registro pela carga, ou o
            Owner que não muda na edição).
    Raises:
        RegraViolada: Owner por nome, sem Owner, ou a pessoa não é de conta ativa com o
            perfil Owner.
    """
    if informado is not None:
        raise RegraViolada(OWNER_POR_NOME, campo="owner")
    if pessoa_id is None and nulo_vale:
        return
    achada = pessoa_id and sessao.scalar(
        _pessoas_dos_owners().where(Pessoa.id == pessoa_id).with_only_columns(Pessoa.id)
    )
    if not achada:
        raise RegraViolada(OWNER_FORA_DA_LISTA, campo="owner")
