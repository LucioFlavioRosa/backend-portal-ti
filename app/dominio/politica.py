"""Quem pode o quê num ativo (`PERFIS-E-PERMISSOES.md`): superusuário, owner ou comum.

Superusuário altera tudo. Owner é o responsável técnico ou de negócio do ativo que tem
conta ligada (`pessoa.usuario_id`), e altera aquele ativo. Comum só lê. Na dúvida, nega.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import UsuarioAtual
from app.dominio.selo import RESPONSAVEL_DE_NEGOCIO, papel_do_aprovador

#: P79 (provisório): o ativo descontinuado continua editável por quem o editava; só a
#: situação é travada (`editar_paisagem.ATIVO_DESCONTINUADO_NAO_VOLTA`).
DESCONTINUADO_SEGUE_EDITAVEL = True

SO_O_OWNER = (
    "Só os responsáveis deste ativo com conta no portal, ou um superusuário, alteram esta "
    "ficha. Peça a um deles."
)


@dataclass(frozen=True)
class AlvoDaEdicao:
    """O ativo do ponto de vista da permissão: quem são as contas dos responsáveis."""

    torre_id: str | None = None
    #: A conta ligada à pessoa responsável técnica; nula sem responsável ou sem conta.
    usuario_tecnico: UUID | None = None
    #: A conta ligada à pessoa responsável de negócio; nula sem responsável ou sem conta.
    usuario_de_negocio: UUID | None = None
    #: O ativo foi descontinuado (situação final).
    descontinuado: bool = False


def e_superusuario(u: UsuarioAtual) -> bool:
    """Diz se a pessoa é superusuário (administra tudo, acessos e perfis, admin geral)."""
    return u.pode("administra_acessos")


def e_owner(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    """Diz se a pessoa é owner do ativo (dono, responsável com conta, técnico ou negócio).

    A ligação é pela conta (`usuario_id`), nunca pelo nome: responsável sem conta e
    homônimo não são owner.
    """
    if u.papel is None or not u.ativo:
        return False
    return u.id in {x for x in (alvo.usuario_tecnico, alvo.usuario_de_negocio) if x}


def pode_editar_ficha(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    """Diz se a pessoa altera este ativo (editar ficha, owner, superusuário, permissão).

    Vale para tudo o que é do ativo: campos, respostas, responsáveis, torre e N2,
    classificação, dependências, tecnologias e exceções, identificadores, divergências,
    evidências, uso e varredura.
    """
    if alvo.descontinuado and not DESCONTINUADO_SEGUE_EDITAVEL:
        return False
    return e_superusuario(u) or e_owner(u, alvo)


def exigir_edicao_da_ficha(u: UsuarioAtual, alvo: AlvoDaEdicao) -> None:
    """Barra quem não é superusuário nem owner deste ativo.

    Raises:
        NaoAutorizado: a pessoa só lê este ativo.
    """
    if not pode_editar_ficha(u, alvo):
        raise NaoAutorizado(SO_O_OWNER)


def pode_aprovar_selo(u: UsuarioAtual, alvo: AlvoDaEdicao, gestao: str | None) -> bool:
    """Diz se a pessoa aprova o selo (certificar, conferir a ficha, aprovação).

    Aprova o superusuário ou o owner que é o aprovador daquele ativo: o responsável de
    negócio fora da TI, o técnico dentro dela.
    """
    if e_superusuario(u):
        return True
    if u.papel is None or not u.ativo:
        return False
    fora_da_ti = papel_do_aprovador(gestao) == RESPONSAVEL_DE_NEGOCIO
    aprovador = alvo.usuario_de_negocio if fora_da_ti else alvo.usuario_tecnico
    return aprovador is not None and u.id == aprovador


def exigir_aprovar_selo(u: UsuarioAtual, alvo: AlvoDaEdicao, gestao: str | None) -> None:
    """Barra quem não aprova o selo deste ativo.

    Raises:
        NaoAutorizado: a pessoa não é o aprovador nem superusuário.
    """
    if not pode_aprovar_selo(u, alvo, gestao):
        raise NaoAutorizado(
            f"Só o {papel_do_aprovador(gestao)} deste ativo aprova o selo. "
            "Peça a ele a conferência da ficha."
        )
