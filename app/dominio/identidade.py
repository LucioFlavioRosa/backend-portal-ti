"""Quem usa o sistema, o que pode fazer e em quais torres pode escrever.

A autorização mora no banco: o Entra ID diz quem é a pessoa; `papel` e
`usuario_escopo` dizem o que ela pode.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from app.dominio.relogio import RelogioDoSistema


class Perfil(StrEnum):
    """Os perfis concedidos (superusuário, Owner, comum), para o `AUTH_MOCK` e a concessão.

    O Owner edita só os ativos de que é o Owner (`ativo.owner_id`).
    """

    SUPERUSUARIO = "superusuario"
    OWNER = "owner"
    COMUM = "comum"


#: As bandeiras de `papel`, na ordem de `PERFIS-E-PERMISSOES.md` §2.
BANDEIRAS = (
    "le_inventario",
    "registra_ativo",
    "edita_ficha_propria",
    "edita_ficha_da_torre",
    "edita_qualquer_ficha",
    "define_responsaveis",
    "classifica_fila",
    "decide_reclassificacao",
    "aprova_selo_de_qualquer_ficha",
    "cadastra_tecnologia",
    "define_radar",
    "aceita_excecao",
    "resolve_divergencia",
    "certifica_ficha",
    "administra_acessos",
    "administra_dicionarios",
    # Varreduras na plataforma, V1: sem recorte de torre.
    "mantem_identificadores",
    # Importação da varredura pela tela (U1): sobe, simula e aplica os CSVs da conciliação.
    "importa_varredura",
    # Inventário de Agentes de IA (PERFIS-E-PERMISSOES.md §7): Governança e Administração.
    "governa_agentes_ia",
    "importa_agentes_ia",
)


@dataclass(frozen=True, slots=True)
class Papel:
    """O que a pessoa pode fazer. Bandeira ausente é `False`: fecha por padrão."""

    codigo: str
    nome: str
    le_inventario: bool = False
    registra_ativo: bool = False
    edita_ficha_propria: bool = False
    edita_ficha_da_torre: bool = False
    edita_qualquer_ficha: bool = False
    define_responsaveis: bool = False
    classifica_fila: bool = False
    decide_reclassificacao: bool = False
    aprova_selo_de_qualquer_ficha: bool = False
    cadastra_tecnologia: bool = False
    define_radar: bool = False
    aceita_excecao: bool = False
    resolve_divergencia: bool = False
    certifica_ficha: bool = False
    administra_acessos: bool = False
    administra_dicionarios: bool = False
    mantem_identificadores: bool = False
    importa_varredura: bool = False
    governa_agentes_ia: bool = False
    importa_agentes_ia: bool = False


@dataclass(frozen=True, slots=True)
class Escopo:
    """Torres em que a pessoa escreve. Vazio e restrito não alcança nenhuma."""

    irrestrito: bool = False
    torres: frozenset[str] = frozenset()

    def alcanca(self, torre_id: str | None) -> bool:
        return self.irrestrito or (torre_id is not None and torre_id in self.torres)

    @classmethod
    def total(cls) -> Escopo:
        return cls(irrestrito=True)


def _hoje_utc() -> date:
    return RelogioDoSistema().hoje()


@dataclass(frozen=True, slots=True)
class UsuarioAtual:
    """Quem está fazendo a requisição."""

    id: UUID
    nome: str
    email: str
    #: Nulo é quem acabou de entrar pelo SSO e ainda não recebeu papel.
    papel: Papel | None
    escopo: Escopo = Escopo()
    externo: bool = False
    acesso_expira_em: date | None = None
    ativo: bool = True
    #: Sessão emitida antes disto foi encerrada por quem saiu.
    sessoes_validas_desde: datetime | None = None

    @property
    def sem_autorizacao(self) -> bool:
        return self.papel is None

    def sessao_encerrada(self, emitida_em_ms: int) -> bool:
        """A sessão foi emitida antes de a pessoa sair?"""
        if self.sessoes_validas_desde is None:
            return False
        return emitida_em_ms < int(self.sessoes_validas_desde.timestamp() * 1000)

    def acesso_vencido(self, hoje: date | None = None) -> bool:
        if self.acesso_expira_em is None:
            return False
        return (hoje or _hoje_utc()) > self.acesso_expira_em

    def pode(self, bandeira: str) -> bool:
        """Lê a bandeira do papel. Sem papel, nada."""
        return self.papel is not None and bool(getattr(self.papel, bandeira))
