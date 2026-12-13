"""Quem pode ser o Owner de um ativo: as pessoas ligadas a contas com o perfil Owner."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.erros import RegraViolada
from app.dominio.politica import BANDEIRA_DO_OWNER
from app.esquemas.organizacao import OwnerDisponivel

OWNER_FORA_DA_LISTA = "Escolha o Owner entre os usuários com perfil Owner."
OWNER_POR_NOME = (
    "O Owner não se informa por nome e e-mail: escolha-o na lista de usuários com perfil "
    "Owner. Quem ainda não está nela pede o perfil a um superusuário."
)


def _pessoas_dos_owners() -> Select:
    """As pessoas ligadas a contas ativas cujo perfil ativo tem a bandeira do Owner."""
    return (
        select(Pessoa)
        .join(Usuario, Usuario.id == Pessoa.usuario_id)
        .join(Papel, Papel.id == Usuario.papel_id)
        .where(Usuario.ativo, Papel.ativo, getattr(Papel, BANDEIRA_DO_OWNER))
    )


def listar_owners(sessao: Session) -> list[OwnerDisponivel]:
    """Lista quem pode ser Owner de ativo (owners, perfil Owner, superusuários, escolher dono).

    Os usuários ativos com o perfil Owner ou Superusuário, pela pessoa ligada à conta. A
    conta sem pessoa ligada não aparece.

    Returns:
        As pessoas, em ordem de nome.
    """
    pessoas = sessao.scalars(_pessoas_dos_owners().order_by(Pessoa.nome, Pessoa.id)).all()
    return [OwnerDisponivel(pessoa_id=p.id, nome=p.nome, email=p.email) for p in pessoas]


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
        raise RegraViolada(OWNER_POR_NOME)
    if pessoa_id is None and nulo_vale:
        return
    achada = pessoa_id and sessao.scalar(
        _pessoas_dos_owners().where(Pessoa.id == pessoa_id).with_only_columns(Pessoa.id)
    )
    if not achada:
        raise RegraViolada(OWNER_FORA_DA_LISTA)
