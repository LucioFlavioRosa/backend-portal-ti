"""A lista "Quem pode virar Owner": contas que respondem por ativos e ainda não têm o perfil."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, exists, literal, select, union_all
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.banco.contas_de_owner import com_perfil_de_owner, conta_em_vigor
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.administrar_acessos import exigir_administrador
from app.dominio.identidade import Perfil, UsuarioAtual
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


def _owner_com_ativos_por_atribuir() -> ColumnElement[bool]:
    """A conta em vigor com o perfil Owner, no ativo de que responde e ainda não é a Owner."""
    return and_(
        conta_em_vigor(),
        exists().where(Papel.id == Usuario.papel_id, Papel.codigo == Perfil.OWNER.value),
        Ativo.owner_id.is_distinct_from(Pessoa.id),
    )


def _ativos_que_responde(
    ordem: int, como: str, coluna: InstrumentedAttribute, condicao: ColumnElement[bool]
) -> Select:
    """Os ativos de que a conta responde pela `coluna`, com o motivo `como`."""
    return (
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
        .where(condicao)
    )


def sugerir_owners(
    sessao: Session, solicitante: UsuarioAtual, *, perfil_pelo_grupo: bool = False
) -> list[SugestaoDeOwner]:
    """Lista quem pode virar Owner (sugestão, transição, responsáveis com conta, sem perfil).

    As contas em vigor ligadas a uma pessoa que é responsável técnica, de negócio ou já está
    no campo Owner de algum ativo, e que ainda não têm o perfil Owner nem Superusuário. Cada
    ativo aparece uma vez por conta, com o motivo que vence em `COMO_RESPONDE`.

    Args:
        perfil_pelo_grupo: com o perfil vindo do grupo do Entra, entram também as contas com
            o perfil Owner que respondem (técnico ou negócio) por ativos de que ainda não são
            a Owner: o grupo deu o perfil, e falta atribuir os ativos.
    Returns:
        As contas em ordem de nome, cada uma com os ativos em ordem de nome.
    Raises:
        NaoAutorizado: quem pede não é superusuário.
    """
    exigir_administrador(solicitante)
    partes = [
        _ativos_que_responde(ordem, como, coluna, _sem_perfil_de_owner())
        for ordem, (como, coluna) in enumerate(COMO_RESPONDE)
    ]
    if perfil_pelo_grupo:
        partes += [
            _ativos_que_responde(ordem, como, coluna, _owner_com_ativos_por_atribuir())
            for ordem, (como, coluna) in enumerate(COMO_RESPONDE)
            if como != "owner_sem_perfil"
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
