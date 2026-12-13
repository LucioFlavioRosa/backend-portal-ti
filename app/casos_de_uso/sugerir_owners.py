"""A lista "Quem pode virar Owner": contas que respondem por ativos e ainda não têm o perfil."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, and_, literal, select, union_all
from sqlalchemy.orm import Session

from app.banco.contas_de_owner import com_perfil_de_owner, conta_em_vigor
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.administrar_acessos import exigir_administrador
from app.dominio.identidade import UsuarioAtual
from app.esquemas.owners import AtivoDaSugestao, SugestaoDeOwner

#: Como a conta responde pelo ativo, na ordem em que um vence o outro no mesmo ativo.
COMO_RESPONDE = (
    ("owner_sem_perfil", Ativo.owner_id),
    ("tecnico", Ativo.responsavel_tecnico_id),
    ("negocio", Ativo.responsavel_negocio_id),
)


def _sem_perfil_de_owner() -> ColumnElement[bool]:
    """A conta em vigor (ativa, acesso não vencido) cujo perfil não dá a bandeira do Owner."""
    return and_(conta_em_vigor(), ~com_perfil_de_owner())


def sugerir_owners(sessao: Session, solicitante: UsuarioAtual) -> list[SugestaoDeOwner]:
    """Lista quem pode virar Owner (sugestão, transição, responsáveis com conta, sem perfil).

    As contas em vigor ligadas a uma pessoa que é responsável técnica, de negócio ou já está
    no campo Owner de algum ativo, e que ainda não têm o perfil Owner nem Superusuário. Cada
    ativo aparece uma vez por conta, com o motivo que vence em `COMO_RESPONDE`.

    Returns:
        As contas em ordem de nome, cada uma com os ativos em ordem de nome.
    Raises:
        NaoAutorizado: quem pede não é superusuário.
    """
    exigir_administrador(solicitante)
    partes = [
        select(
            Usuario.id.label("usuario_id"),
            Ativo.id.label("ativo_id"),
            Ativo.nome.label("ativo_nome"),
            literal(ordem).label("ordem"),
            literal(como).label("como"),
        )
        .select_from(Usuario)
        .join(Pessoa, Pessoa.usuario_id == Usuario.id)
        .join(Ativo, coluna == Pessoa.id)
        .where(_sem_perfil_de_owner())
        for ordem, (como, coluna) in enumerate(COMO_RESPONDE)
    ]
    linhas = sessao.execute(union_all(*partes)).all()
    por_conta: dict[UUID, dict[UUID, AtivoDaSugestao]] = {}
    for linha in sorted(linhas, key=lambda x: x.ordem):
        ativos = por_conta.setdefault(linha.usuario_id, {})
        ativos.setdefault(
            linha.ativo_id,
            AtivoDaSugestao(id=linha.ativo_id, nome=linha.ativo_nome, como=linha.como),
        )
    if not por_conta:
        return []
    contas = sessao.execute(
        select(Usuario, Papel.codigo)
        .outerjoin(Papel, Papel.id == Usuario.papel_id)
        .where(Usuario.id.in_(por_conta))
        .order_by(Usuario.nome, Usuario.id)
    ).all()
    return [
        SugestaoDeOwner(
            usuario_id=conta.id,
            nome=conta.nome,
            email=str(conta.email),
            perfil=perfil,
            ativos=sorted(por_conta[conta.id].values(), key=lambda a: (a.nome, str(a.id))),
        )
        for conta, perfil in contas
    ]
