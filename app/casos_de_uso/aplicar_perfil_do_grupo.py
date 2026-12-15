"""Aplica o perfil que vem dos grupos do Entra, no login e a cada releitura.

A decisão é do domínio (`dominio/perfil_pelo_grupo.py`), a mesma no login e na releitura; a
escrita é da função `aplicar_perfil_do_grupo` do banco, que confere de novo sob o cadeado,
recusa a decisão tomada sobre uma conta que mudou, guarda o último superusuário e deixa a
trilha. Se a Graph não responde, vale o último perfil, e o caso fica no log.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.configuracao import Configuracao
from app.dominio.perfil_pelo_grupo import (
    GruposDosPerfis,
    PerfilDoGrupo,
    e_convidado,
    perfil_pelo_grupo,
)
from app.observabilidade import obter_logger
from app.seguranca.cache_de_autorizacao import esquecer_em_todos
from app.seguranca.diretorio_entra import DiretorioIndisponivel, LeitorDeGrupos, MembrosDosGrupos
from app.seguranca.oidc import Identidade

logger = obter_logger("acesso")

_GRAPH_FORA = "Grupos do Entra indisponíveis %s: vale o último perfil."


@dataclass(frozen=True, slots=True)
class LoginPeloGrupo:
    """O que o login leva ao provisionamento com o perfil pelo grupo ligado (token, decisão).

    `decisao` nula: a Graph não deu os grupos; vale o último perfil, e só a classificação
    `convidado` é gravada.
    """

    decisao: PerfilDoGrupo | None
    convidado: bool


def grupos_dos_perfis(configuracao: Configuracao) -> GruposDosPerfis | None:
    """Monta a configuração do perfil pelo grupo; nada com o modo desligado (modo, grupos)."""
    if not configuracao.perfis_pelo_entra:
        return None
    return GruposDosPerfis(
        superusuario=configuracao.entra_grupo_superusuario_id,
        owner=configuracao.entra_grupo_owner_id,
        comum=configuracao.grupo_do_comum,
        dominios_de_parceiros=frozenset(configuracao.dominios_de_parceiros),
        dominios_da_aegea=frozenset(configuracao.dominios_da_aegea),
    )


def ler_membros(leitor: LeitorDeGrupos | None, modo: GruposDosPerfis) -> MembrosDosGrupos | None:
    """Lê na Graph os membros dos grupos dos perfis, antes de usar o banco (releitura, grupos).

    Quem chama lê antes de abrir a transação: o pedido à Graph não segura conexão do banco.

    Returns:
        Os membros e quando a lista mais antiga foi lida, ou nada se a Graph não respondeu.
    """
    try:
        if leitor is None:
            raise DiretorioIndisponivel("Graph não configurada (tenant ou client id).")
        return leitor.membros_dos_grupos(modo.ids())
    except DiretorioIndisponivel as erro:
        logger.info("Membros dos grupos do Entra indisponíveis. %s", erro)
        return None


def decidir_no_login(
    identidade: Identidade, modo: GruposDosPerfis, leitor: LeitorDeGrupos | None
) -> LoginPeloGrupo:
    """Classifica a conta e decide o perfil do login pelos grupos do token (login, overage).

    Convidada é a conta sem e-mail da casa ou com a marca de convidado no token. No overage
    (lista de grupos fora do token), os grupos vêm da Graph.

    Args:
        identidade: o `id_token` validado.
        leitor: a Graph, usada só no overage de quem segue o grupo.
    """
    convidado = e_convidado(
        identidade.email, marca_de_convidado=identidade.externo, modo=modo
    )
    decisao = perfil_pelo_grupo(
        identidade.grupos, convidado=convidado, email=identidade.email, modo=modo
    )
    if decisao is not None and decisao.segue_o_grupo and identidade.grupos_em_excesso:
        membros = ler_membros(leitor, modo)
        if membros is None:
            logger.warning(
                _GRAPH_FORA, "no login", extra={"entra_object_id": identidade.entra_object_id}
            )
            decisao = None
        else:
            decisao = perfil_pelo_grupo(
                membros.de(identidade.entra_object_id),
                convidado=convidado,
                email=identidade.email,
                modo=modo,
            )
    return LoginPeloGrupo(decisao=decisao, convidado=convidado)


def aplicar(sessao: Session, registro: Usuario, login: LoginPeloGrupo) -> bool:
    """Grava no login a classificação e o perfil do grupo pela função do banco (trocar, tirar).

    Quem chama não pode ter escrito na linha da conta antes, nesta transação.

    Returns:
        True se algo mudou.
    """
    return _na_funcao(sessao, registro, login.decisao, convidado_do_token=login.convidado)


def reler(
    sessao: Session,
    usuario_id: UUID,
    modo: GruposDosPerfis,
    membros: MembrosDosGrupos | None,
) -> bool:
    """Reaplica o perfil pelos membros dos grupos (releitura, cache vencido, 5 minutos).

    A mesma regra do login, com a classificação que o login gravou. A conta ainda não
    classificada não ganha nem perde nada até o próximo login.

    Args:
        membros: o que `ler_membros` leu antes da transação; nada, a Graph não respondeu.
    Returns:
        True se algo mudou.
    """
    registro = sessao.get(Usuario, usuario_id)
    if registro is None or not registro.ativo:
        return False
    email = str(registro.email)
    if registro.convidado is None:
        logger.info(
            "Conta ainda não classificada como convidada ou interna: o perfil fica até o "
            "próximo login.",
            extra={"usuario_id": str(usuario_id)},
        )
        return False
    decisao = perfil_pelo_grupo(
        membros.de(registro.entra_object_id) if membros else (),
        convidado=registro.convidado,
        email=email,
        modo=modo,
    )
    if decisao is not None and decisao.segue_o_grupo and membros is None:
        logger.warning(_GRAPH_FORA, "na releitura", extra={"usuario_id": str(usuario_id)})
        return False
    return _na_funcao(
        sessao, registro, decisao, visto=(registro.convidado, email)
    )


def _na_funcao(
    sessao: Session,
    registro: Usuario,
    decisao: PerfilDoGrupo | None,
    *,
    convidado_do_token: bool | None = None,
    visto: tuple[bool, str] | None = None,
) -> bool:
    """Chama `aplicar_perfil_do_grupo` do banco e registra o que ela devolveu.

    Args:
        decisao: nula grava só a classificação do login.
        convidado_do_token: a classificação do login; nula na releitura.
        visto: a classificação e o e-mail sobre os quais a releitura decidiu.
    """
    if not registro.ativo:
        return False
    sessao.flush()
    resultado = sessao.scalar(
        text(
            "select aplicar_perfil_do_grupo(:alvo, cast(:codigo as text), "
            "cast(:segue as boolean), cast(:convidado as boolean), "
            "cast(:convidado_visto as boolean), cast(:email_visto as text))"
        ),
        {
            "alvo": registro.id,
            "codigo": decisao.perfil.value if decisao and decisao.perfil else None,
            "segue": decisao.segue_o_grupo if decisao else None,
            "convidado": convidado_do_token,
            "convidado_visto": visto[0] if visto else None,
            "email_visto": visto[1] if visto else None,
        },
    )
    sessao.refresh(registro)
    extra = {"usuario_id": str(registro.id)}
    if resultado == "retido":
        logger.warning(
            "O grupo do Entra tiraria o perfil de superusuário, mantido: o portal precisa de "
            "um superusuário em vigor.",
            extra=extra,
        )
    elif resultado == "obsoleta":
        logger.info(
            "A conta mudou enquanto o perfil do grupo era decidido: fica para a próxima "
            "releitura.",
            extra=extra,
        )
    if resultado != "mudou":
        return False
    # Outra instância desta conta pode estar no cache com o perfil antigo.
    esquecer_em_todos(registro.id)
    return True
