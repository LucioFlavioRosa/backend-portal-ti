"""Ler as varreduras brutas do Entra ID: aplicativos, logins por aplicativo e último login.

Regra pura, sem banco. Do `entra_service_principals` só se lê o par `appId` ↔ nome do
aplicativo (e se é da Microsoft); dos logins, só contagens e datas. Nenhum nome de pessoa,
e-mail ou IP existe nestes arquivos, e nenhum outro campo é lido.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitores.campos_da_linha import contagem, data, texto, verdadeiro

FONTE = "entra"
PERIODO_PADRAO = 30

RECONHECE: dict[str, frozenset[str]] = {
    "entra_service_principals": frozenset({"appId", "displayName", "publicadoPelaMicrosoft"}),
    "entra_signins_por_aplicacao_30d": frozenset(
        {"appDisplayName", "signInsComSucesso", "signInsComFalha"}
    ),
    "entra_sp_ultima_atividade": frozenset({"appId", "ultimoSignIn"}),
}
#: 0: monta o índice da coleta (nome do aplicativo → ativo); 1: precisa dele já lido.
ORDEM = {
    "entra_service_principals": 0,
    "entra_signins_por_aplicacao_30d": 1,
    "entra_sp_ultima_atividade": 1,
}
_GUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

Chave = tuple[str, str]
"""(tipo de identificador técnico, valor): o que se procura em `ativo_identificador`."""


def _app_id(campos: Mapping[str, str]) -> str:
    valor = texto(campos, "appId")
    if not valor or not _GUID.fullmatch(valor):
        raise RegraViolada("O `appId` está vazio ou não é um GUID.")
    return valor.lower()


def nome_do_app(nome: str | None) -> str:
    """O nome do aplicativo como chave do índice (sem espaços repetidos, minúsculas)."""
    return " ".join((nome or "").split()).lower()


def _nome(campos: Mapping[str, str], coluna: str) -> str:
    nome = texto(campos, coluna)
    if not nome:
        raise RegraViolada(f"A linha veio sem `{coluna}`.")
    if len(nome) > 500:
        raise RegraViolada(f"`{coluna}` passa de 500 caracteres.")
    if motivo := motivo_de_contato(nome):
        raise RegraViolada(motivo)
    return nome


@dataclass(frozen=True)
class PrincipalLido:
    """Um aplicativo do Entra ID (service principal): o `appId`, o nome e se é da Microsoft."""

    app_id: str
    nome: str
    da_microsoft: bool

    def chaves(self) -> tuple[Chave, ...]:
        return (("entra_app_id", self.app_id),)

    def nome_de_sistema(self) -> tuple[str, Chave] | None:
        """O nome comparado com o dos ativos (nome parecido) e o `appId` que ele sugere.

        Os aplicativos publicados pela Microsoft (Teams, Office) não viram sugestão: não são
        sistemas da Aegea.
        """
        return None if self.da_microsoft else (self.nome, self.chaves()[0])


def ler_principal(campos: Mapping[str, str]) -> PrincipalLido:
    """Lê uma linha do `entra_service_principals` (aplicativo, enterprise app, identidade).

    Raises:
        RegraViolada: sem `appId` válido ou sem nome, ou nome com e-mail ou IP.
    """
    return PrincipalLido(
        app_id=_app_id(campos),
        nome=_nome(campos, "displayName"),
        da_microsoft=verdadeiro(campos, "publicadoPelaMicrosoft"),
    )


@dataclass(frozen=True)
class LoginsLidos:
    """Os logins de um aplicativo no período (sucesso, falha), pelo nome do aplicativo."""

    nome_do_app: str
    sucesso: int
    falha: int
    periodo_dias: int


def periodo_em_dias(valor: str | None) -> int:
    """Os dias do período do relatório ("D30", "30", "30 dias"); vazio é 30."""
    m = re.search(r"\d{1,3}", valor or "")
    return int(m.group()) if m and int(m.group()) > 0 else PERIODO_PADRAO


def ler_logins(campos: Mapping[str, str]) -> LoginsLidos:
    """Lê uma linha do `entra_signins_por_aplicacao_30d` (logins com sucesso e com falha).

    Raises:
        RegraViolada: sem o nome do aplicativo, ou contagem que não é inteira.
    """
    return LoginsLidos(
        nome_do_app=nome_do_app(_nome(campos, "appDisplayName")),
        sucesso=contagem(campos, "signInsComSucesso") or 0,
        falha=contagem(campos, "signInsComFalha") or 0,
        periodo_dias=periodo_em_dias(texto(campos, "periodo")),
    )


@dataclass(frozen=True)
class UltimaAtividadeLida:
    """O último login de um aplicativo (`appId`); nulo quando o relatório não tem data."""

    app_id: str
    ultimo_login: date | None

    def chaves(self) -> tuple[Chave, ...]:
        return (("entra_app_id", self.app_id),)


def ler_ultima_atividade(campos: Mapping[str, str]) -> UltimaAtividadeLida:
    """Lê uma linha do `entra_sp_ultima_atividade` (último login, última atividade).

    Raises:
        RegraViolada: sem `appId` válido, ou `ultimoSignIn` que não é data.
    """
    return UltimaAtividadeLida(app_id=_app_id(campos), ultimo_login=data(campos, "ultimoSignIn"))
