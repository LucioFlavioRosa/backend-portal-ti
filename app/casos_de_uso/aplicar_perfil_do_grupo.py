"""Aplica o perfil que vem dos grupos do Entra, no login e a cada releitura (etapa GRP).

A decisão é do domínio (`dominio/perfil_pelo_grupo.py`); a escrita é da função
`aplicar_perfil_do_grupo` do banco (0052), que guarda o último superusuário e grava a trilha.
Se a Graph não responde, vale o último perfil (A2), e o caso fica no log.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Papel, Usuario
from app.configuracao import Configuracao
from app.dominio.perfil_pelo_grupo import (
    NAO_DECIDE,
    GruposDosPerfis,
    PerfilDoGrupo,
    perfil_pelo_grupo,
)
from app.observabilidade import obter_logger
from app.seguranca.cache_de_autorizacao import esquecer_em_todos
from app.seguranca.diretorio_entra import DiretorioIndisponivel, LeitorDeGrupos
from app.seguranca.oidc import Identidade

logger = obter_logger("acesso")


def grupos_dos_perfis(configuracao: Configuracao) -> GruposDosPerfis | None:
    """Monta a configuração do perfil pelo grupo, ou nada com o modo desligado (modo, grupos)."""
    if not configuracao.perfis_pelo_entra:
        return None
    return GruposDosPerfis(
        superusuario=configuracao.entra_grupo_superusuario_id,
        owner=configuracao.entra_grupo_owner_id,
        comum=configuracao.grupo_do_comum,
        dominios_de_parceiros=frozenset(
            d.strip().lower() for d in configuracao.dominios_de_parceiros if d.strip()
        ),
    )


def decidir_no_login(
    identidade: Identidade, grupos: GruposDosPerfis, leitor: LeitorDeGrupos | None
) -> PerfilDoGrupo:
    """Decide o perfil do login pelos grupos do token ou, no overage, da Graph (CA-290, CA-296).

    Args:
        identidade: o `id_token` validado.
        grupos: a configuração do modo.
        leitor: a Graph, usada só quando o token não traz a lista de grupos.
    Returns:
        O perfil do grupo; `NAO_DECIDE` se a lista era necessária e a Graph não a deu.
    """
    da_pessoa = identidade.grupos
    if identidade.grupos_em_excesso:
        try:
            if leitor is None:
                raise DiretorioIndisponivel("Graph não configurada (tenant ou client id).")
            da_pessoa = leitor.grupos_de(identidade.entra_object_id, grupos.ids())
        except DiretorioIndisponivel as erro:
            logger.warning(
                "Grupos do login fora do token e a Graph indisponível: vale o último perfil. %s",
                erro,
                extra={"entra_object_id": identidade.entra_object_id},
            )
            return NAO_DECIDE
    return perfil_pelo_grupo(
        da_pessoa,
        externo=identidade.externo,
        email=identidade.email,
        grupos_dos_perfis=grupos,
    )


def aplicar(sessao: Session, registro: Usuario, decisao: PerfilDoGrupo) -> bool:
    """Grava o perfil do grupo pela função do banco (trocar, tirar, perfil pelo grupo, Entra).

    Não mexe em conta desativada nem no externo do fluxo manual. Quando o grupo tiraria o
    perfil do último superusuário ativo, o banco o mantém (CA-295) e o caso vai para o log.

    Returns:
        True se o perfil mudou.
    """
    if not decisao.decide or not registro.ativo:
        return False
    codigo = decisao.perfil.value if decisao.perfil else None
    sessao.flush()
    mudou = bool(
        sessao.scalar(
            text("select aplicar_perfil_do_grupo(:alvo, :codigo)"),
            {"alvo": registro.id, "codigo": codigo},
        )
    )
    sessao.refresh(registro)
    if mudou:
        # Outra instância desta pessoa pode estar no cache com o perfil antigo.
        esquecer_em_todos(registro.id)
        return True
    atual = sessao.scalar(select(Papel.codigo).where(Papel.id == registro.papel_id))
    if atual != codigo and not registro.externo:
        logger.warning(
            "O grupo do Entra tiraria o perfil %s, mantido: o portal precisa de um superusuário "
            "ativo (ou outra alteração de acesso estava em andamento).",
            atual,
            extra={"usuario_id": str(registro.id), "perfil_do_grupo": codigo},
        )
    return False


def reler(
    sessao: Session, usuario_id: UUID, grupos: GruposDosPerfis, leitor: LeitorDeGrupos | None
) -> bool:
    """Relê os grupos na Graph e reaplica o perfil (releitura a cada 5 minutos, CA-291, CA-296).

    Chamada quando o cache de autorização vence. Se a Graph não responde, vale o último perfil.
    Só troca ou tira um perfil que existe: dar perfil a quem não tem é do login, que sabe pelo
    token se a pessoa é convidada. Assim a releitura não precisa ler o usuário na Graph, e o
    externo do fluxo manual fica de fora pela própria função do banco (`externo`).

    Returns:
        True se o perfil mudou; quem chama confirma a transação, para a troca valer mesmo que o
        pedido seja recusado em seguida por falta de perfil.
    """
    registro = sessao.get(Usuario, usuario_id)
    if registro is None or not registro.ativo or registro.papel_id is None or registro.externo:
        return False
    try:
        if leitor is None:
            raise DiretorioIndisponivel("Graph não configurada (tenant ou client id).")
        da_pessoa = leitor.grupos_de(registro.entra_object_id, grupos.ids())
    except DiretorioIndisponivel as erro:
        logger.warning(
            "Releitura dos grupos do Entra falhou: vale o último perfil. %s",
            erro,
            extra={"usuario_id": str(usuario_id)},
        )
        return False
    decisao = perfil_pelo_grupo(
        da_pessoa, externo=False, email=str(registro.email), grupos_dos_perfis=grupos
    )
    return aplicar(sessao, registro, decisao)
