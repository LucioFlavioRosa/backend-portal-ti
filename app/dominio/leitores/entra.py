"""Ler as varreduras brutas do Entra ID: aplicativos, logins por aplicativo e último login.

Regra pura, sem banco. Do `entra_service_principals` só se lê o par `appId` ↔ nome do
aplicativo (e se é da Microsoft); dos logins, só contagens e datas. Nenhum nome de pessoa,
e-mail ou IP existe nestes arquivos, e nenhum outro campo é lido.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    Identificador,
    Ponta,
    Valor,
)
from app.dominio.leitores.campos_da_linha import contagem, data, texto, verdadeiro
from app.dominio.login import LoginDaColeta

FONTE = "entra"
PERIODO_PADRAO = 30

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


# -- o encaixe na importação bruta (contrato 1A, B1) --------------------------------------------

#: Os aplicativos casados pelo `appId`: o índice da coleta para os logins por nome.
GRUPO_APP = "app_entra"
#: O login do ativo: contagens e último login; a mesma chave junta os aplicativos dele.
GRUPO_LOGIN = "login_entra"
CHAVE_LOGIN = "entra"
#: Identificador que só existe na importação: o nome de um aplicativo que já casou nela.
APP_DA_COLETA = "app_da_coleta"
#: A linha do último login sem data: só contagem (não diz uso nem falta de uso).
SEM_DATA_DE_LOGIN = "sem_data_de_login"


def dados_dos_logins(lidos: LoginsLidos) -> dict[str, Valor]:
    """Sucesso e falha somam entre os aplicativos do ativo; o período fica como texto.

    Texto com três algarismos ("030"): na área o texto maior fica, e "030" > "007".
    """
    periodo = f"{lidos.periodo_dias:03d}"
    return {"sucesso": lidos.sucesso, "falha": lidos.falha, "periodo_dias": periodo}


def login_dos_dados(dados: Mapping[str, Valor]) -> LoginDaColeta:
    """O login do ativo de volta, dos dados guardados na área (para aplicar)."""
    periodo = dados.get("periodo_dias")
    quando = dados.get("ultimo_login")
    return LoginDaColeta(
        periodo_dias=int(periodo) if isinstance(periodo, str) and periodo.isdigit() else None,
        sucesso=dados["sucesso"] if isinstance(dados.get("sucesso"), int) else None,
        falha=dados["falha"] if isinstance(dados.get("falha"), int) else None,
        ultimo_login=date.fromisoformat(quando) if isinstance(quando, str) and quando else None,
    )


@dataclass(frozen=True)
class LeitorDeAplicativos:
    """Lê o `entra_service_principals`: casa cada aplicativo pelo `appId` (ou nome parecido)."""

    tipo: str = "entra_service_principals"
    grupos: frozenset[str] = frozenset({GRUPO_APP})

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem]:
        try:
            p = ler_principal(linha)
        except RegraViolada:
            return [REJEITADA]
        sistema = p.nome_de_sistema()
        ponta = Ponta(
            tuple(Identificador(tipo, valor) for tipo, valor in p.chaves()),
            nome=sistema[0] if sistema else None,
        )
        return [Achado(GRUPO_APP, nome_do_app(p.nome), ponta)]


@dataclass(frozen=True)
class LeitorDeLogins:
    """Lê o `entra_signins_por_aplicacao_30d`: o aplicativo pelo nome, no índice da coleta."""

    tipo: str = "entra_signins_por_aplicacao_30d"
    grupos: frozenset[str] = frozenset({GRUPO_LOGIN})
    #: Lido depois dos aplicativos da mesma importação (o nome casa por eles).
    depois_de: frozenset[str] = frozenset({"entra_service_principals"})

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem]:
        try:
            lidos = ler_logins(linha)
        except RegraViolada:
            return [REJEITADA]
        ponta = Ponta((Identificador(APP_DA_COLETA, lidos.nome_do_app),))
        return [Achado(GRUPO_LOGIN, CHAVE_LOGIN, ponta, None, dados_dos_logins(lidos))]


@dataclass(frozen=True)
class LeitorDaUltimaAtividade:
    """Lê o `entra_sp_ultima_atividade`: o último login de cada aplicativo pelo `appId`."""

    tipo: str = "entra_sp_ultima_atividade"
    grupos: frozenset[str] = frozenset({GRUPO_LOGIN})

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem]:
        try:
            lida = ler_ultima_atividade(linha)
        except RegraViolada:
            return [REJEITADA]
        if lida.ultimo_login is None:
            return [Contagem(SEM_DATA_DE_LOGIN)]
        ponta = Ponta(tuple(Identificador(tipo, valor) for tipo, valor in lida.chaves()))
        dados: dict[str, Valor] = {"ultimo_login": lida.ultimo_login.isoformat()}
        return [Achado(GRUPO_LOGIN, CHAVE_LOGIN, ponta, None, dados)]


#: tipo → leitor, para a lista da importação bruta (`LEITORES`).
LEITORES_DO_ENTRA = {
    leitor.tipo: leitor
    for leitor in (LeitorDeAplicativos(), LeitorDeLogins(), LeitorDaUltimaAtividade())
}
