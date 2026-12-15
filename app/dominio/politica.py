"""Quem pode o quê num ativo (`PERFIS-E-PERMISSOES.md`): superusuário, Owner ou comum.

Superusuário altera tudo. O Owner do ativo é o usuário com o perfil Owner que está no campo
Owner do ativo (`ativo.owner_id`, ligado à conta pela `pessoa.usuario_id`), e altera aquele
ativo. Os responsáveis técnico e de negócio são informação e não dão edição. Comum só lê.
Na dúvida, nega.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import UsuarioAtual

#: P79 (provisório): o ativo descontinuado continua editável por quem o editava; só a
#: situação é travada (`editar_paisagem.ATIVO_DESCONTINUADO_NAO_VOLTA`).
DESCONTINUADO_SEGUE_EDITAVEL = True

SO_O_OWNER = (
    "Só o Owner deste ativo, ou um superusuário, altera esta ficha. Peça a um deles."
)
SO_O_OWNER_APROVA = (
    "Só o Owner deste ativo, ou um superusuário, aprova o selo. "
    "Peça a um deles a conferência da ficha."
)
#: A bandeira do perfil que deixa o Owner do ativo editá-lo: os perfis Owner e Superusuário.
BANDEIRA_QUE_DA_O_PERFIL_OWNER = "edita_ficha_propria"


@dataclass(frozen=True)
class AlvoDaEdicao:
    """O ativo do ponto de vista da permissão: a conta do Owner, a torre e a situação."""

    torre_id: str | None = None
    #: O ativo foi descontinuado (situação final).
    descontinuado: bool = False
    #: A conta ligada à pessoa do campo Owner (`owner_id`); nula sem Owner ou sem conta.
    usuario_owner: UUID | None = None


def e_superusuario(u: UsuarioAtual) -> bool:
    """Diz se a pessoa é superusuário (administra tudo, acessos e perfis, admin geral)."""
    return u.pode("administra_acessos")


#: O painel de pendências com a base inteira (superusuário).
PENDENCIAS_DE_TODOS = "todos"
#: O painel de pendências só com os ativos de que a pessoa é Owner (perfil Owner).
PENDENCIAS_PROPRIAS = "proprios"


def alcance_das_pendencias(u: UsuarioAtual) -> str | None:
    """Diz que ativos o painel de pendências mostra à conta (início, painel, recorte, Owner).

    Returns:
        `PENDENCIAS_DE_TODOS` ao superusuário, `PENDENCIAS_PROPRIAS` a quem tem o perfil
        Owner e None aos demais, que não veem o painel.
    """
    if e_superusuario(u):
        return PENDENCIAS_DE_TODOS
    return PENDENCIAS_PROPRIAS if tem_perfil_de_owner(u) else None


def tem_perfil_de_owner(u: UsuarioAtual) -> bool:
    """Diz se a conta pode ser Owner de ativo (perfil Owner ou Superusuário, dono, em vigor).

    Mesma régua de `banco.contas_de_owner.pode_ser_owner`: conta ativa, acesso não vencido
    e perfil com a bandeira.
    """
    return (
        u.papel is not None
        and u.ativo
        and not u.acesso_vencido()
        and u.pode(BANDEIRA_QUE_DA_O_PERFIL_OWNER)
    )


def e_owner_do_ativo(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    """Diz se a pessoa é o Owner deste ativo (dono, owner_id, perfil Owner, edição própria).

    É o Owner quem tem o perfil Owner (a bandeira `edita_ficha_propria`) e é a conta da
    pessoa no campo Owner do ativo. A ligação é pela conta, nunca pelo nome: Owner sem
    conta, homônimo ou conta sem o perfil não são o Owner.
    """
    return tem_perfil_de_owner(u) and alvo.usuario_owner is not None and u.id == alvo.usuario_owner


def pode_editar_ficha(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    """Diz se a pessoa altera este ativo (editar ficha, Owner, superusuário, permissão).

    Vale para tudo o que é do ativo: campos, respostas, responsáveis, torre e N2,
    classificação, dependências, tecnologias e exceções, identificadores, divergências,
    evidências, documentação, uso e varredura.
    """
    if alvo.descontinuado and not DESCONTINUADO_SEGUE_EDITAVEL:
        return False
    return e_superusuario(u) or e_owner_do_ativo(u, alvo)


def exigir_edicao_da_ficha(u: UsuarioAtual, alvo: AlvoDaEdicao) -> None:
    """Barra quem não é superusuário nem o Owner deste ativo.

    Raises:
        NaoAutorizado: a pessoa só lê este ativo.
    """
    if not pode_editar_ficha(u, alvo):
        raise NaoAutorizado(SO_O_OWNER)


def pode_aprovar_selo(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    """Diz se a pessoa aprova o selo (certificar, conferir a ficha, aprovação, aprovador).

    Aprova o superusuário ou o Owner do ativo com o perfil Owner, dentro ou fora da TI. Os
    responsáveis técnico e de negócio não aprovam.
    """
    return e_superusuario(u) or e_owner_do_ativo(u, alvo)


def exigir_aprovar_selo(u: UsuarioAtual, alvo: AlvoDaEdicao) -> None:
    """Barra quem não aprova o selo deste ativo.

    Raises:
        NaoAutorizado: a pessoa não é o Owner do ativo nem superusuário.
    """
    if not pode_aprovar_selo(u, alvo):
        raise NaoAutorizado(SO_O_OWNER_APROVA)
