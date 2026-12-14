"""Aplica o perfil que vem dos grupos do Entra, no login e a cada releitura.

A decisão é do domínio (`dominio/perfil_pelo_grupo.py`), a mesma no login e na releitura; a
escrita é da função `aplicar_perfil_do_grupo` do banco, que confere de novo sob o cadeado,
guarda o último superusuário e deixa a trilha. Se a Graph não responde, vale o último perfil,
e o caso fica no log.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Papel, Usuario
from app.configuracao import Configuracao
from app.dominio.perfil_pelo_grupo import GruposDosPerfis, PerfilDoGrupo, perfil_pelo_grupo
from app.observabilidade import obter_logger
from app.seguranca.cache_de_autorizacao import esquecer_em_todos
from app.seguranca.diretorio_entra import DiretorioIndisponivel, LeitorDeGrupos
from app.seguranca.oidc import Identidade

logger = obter_logger("acesso")


@dataclass(frozen=True, slots=True)
class LoginPeloGrupo:
    """O que o login leva ao provisionamento com o perfil pelo grupo ligado (token, decisão).

    `decisao` nula: a Graph não deu os grupos, e vale o último perfil. `convidado` nulo (na
    releitura) mantém a marca que o login gravou.
    """

    decisao: PerfilDoGrupo | None
    convidado: bool | None


def grupos_dos_perfis(configuracao: Configuracao) -> GruposDosPerfis | None:
    """Monta a configuração do perfil pelo grupo; nada com o modo desligado (modo, grupos)."""
    if not configuracao.perfis_pelo_entra:
        return None
    return GruposDosPerfis(
        superusuario=configuracao.entra_grupo_superusuario_id,
        owner=configuracao.entra_grupo_owner_id,
        comum=configuracao.grupo_do_comum,
        dominios_de_parceiros=frozenset(configuracao.dominios_de_parceiros),
    )


def _grupos_na_graph(
    leitor: LeitorDeGrupos | None, oid: str, modo: GruposDosPerfis, quando: str
) -> tuple[str, ...] | None:
    """Lê os grupos da conta na Graph; se ela não responde, registra e devolve nada (falha, indisponível).

    Args:
        quando: o momento, para o log ("no login", "na releitura").
    Returns:
        Os grupos da conta, ou nulo: vale o último perfil.
    """
    try:
        if leitor is None:
            raise DiretorioIndisponivel("Graph não configurada (tenant ou client id).")
        return leitor.grupos_de(oid, modo.ids())
    except DiretorioIndisponivel as erro:
        logger.warning(
            "Grupos do Entra indisponíveis %s: vale o último perfil. %s",
            quando,
            erro,
            extra={"entra_object_id": oid},
        )
        return None


def _decidir(
    *,
    convidado: bool,
    email: str,
    oid: str,
    grupos_do_token: tuple[str, ...] | None,
    modo: GruposDosPerfis,
    leitor: LeitorDeGrupos | None,
    quando: str,
) -> PerfilDoGrupo | None:
    """Decide o perfil do grupo, lendo a Graph só quando a conta segue o grupo e precisa.

    Args:
        grupos_do_token: os grupos do `id_token`; nulo manda ler na Graph.
    Returns:
        A decisão, ou nula se a Graph não deu os grupos (vale o último perfil).
    """
    sem_grupos = perfil_pelo_grupo((), externo=convidado, email=email, modo=modo)
    if not sem_grupos.segue_o_grupo:
        return sem_grupos
    grupos = grupos_do_token
    if grupos is None:
        grupos = _grupos_na_graph(leitor, oid, modo, quando)
    if grupos is None:
        return None
    return perfil_pelo_grupo(grupos, externo=convidado, email=email, modo=modo)


def decidir_no_login(
    identidade: Identidade, modo: GruposDosPerfis, leitor: LeitorDeGrupos | None
) -> LoginPeloGrupo:
    """Decide o perfil do login pelos grupos do token ou, no overage, da Graph (login, grupos).

    Args:
        identidade: o `id_token` validado; dele vem a marca de convidado.
        leitor: a Graph, usada só quando o token não traz a lista de grupos.
    """
    decisao = _decidir(
        convidado=identidade.externo,
        email=identidade.email,
        oid=identidade.entra_object_id,
        grupos_do_token=None if identidade.grupos_em_excesso else identidade.grupos,
        modo=modo,
        leitor=leitor,
        quando="no login",
    )
    return LoginPeloGrupo(decisao=decisao, convidado=identidade.externo)


def aplicar(sessao: Session, registro: Usuario, login: LoginPeloGrupo) -> bool:
    """Grava o perfil do grupo e a marca de convidado pela função do banco (trocar, tirar).

    Não mexe em conta desativada nem no perfil dado à mão a quem não segue o grupo. Quando o
    grupo tiraria o perfil do último superusuário em vigor, o banco o mantém e o caso vai
    para o log. Quem chama não pode ter escrito na linha da conta antes, nesta transação.

    Args:
        login: a decisão; `convidado` nulo mantém a marca gravada (releitura).
    Returns:
        True se algo mudou.
    """
    if not registro.ativo or login.decisao is None:
        return False
    decisao = login.decisao
    codigo = decisao.perfil.value if decisao.perfil else None
    sessao.flush()
    mudou = bool(
        sessao.scalar(
            text(
                "select aplicar_perfil_do_grupo("
                ":alvo, cast(:codigo as text), :segue, cast(:convidado as boolean))"
            ),
            {
                "alvo": registro.id,
                "codigo": codigo,
                "segue": decisao.segue_o_grupo,
                "convidado": login.convidado,
            },
        )
    )
    sessao.refresh(registro)
    if mudou:
        # Outra instância desta conta pode estar no cache com o perfil antigo.
        esquecer_em_todos(registro.id)
    atual = sessao.scalar(select(Papel.codigo).where(Papel.id == registro.papel_id))
    if decisao.segue_o_grupo and atual != codigo:
        logger.warning(
            "O grupo do Entra tiraria o perfil %s, mantido: o portal precisa de um "
            "superusuário em vigor.",
            atual,
            extra={"usuario_id": str(registro.id), "perfil_do_grupo": codigo},
        )
    return mudou


def reler(
    sessao: Session, usuario_id: UUID, modo: GruposDosPerfis, leitor: LeitorDeGrupos | None
) -> bool:
    """Relê os grupos na Graph e reaplica o perfil (releitura, cache vencido, 5 minutos).

    A mesma regra do login, com a marca de convidado que o login gravou.

    Returns:
        True se algo mudou.
    """
    registro = sessao.get(Usuario, usuario_id)
    if registro is None or not registro.ativo:
        return False
    decisao = _decidir(
        convidado=registro.convidado,
        email=str(registro.email),
        oid=registro.entra_object_id,
        grupos_do_token=None,
        modo=modo,
        leitor=leitor,
        quando="na releitura",
    )
    return aplicar(sessao, registro, LoginPeloGrupo(decisao=decisao, convidado=None))
