"""Ler as varreduras brutas do Entra ID: aplicativos, logins por aplicativo e último login.

Regra pura, sem banco. Do `entra_service_principals` só se lê o par `appId` ↔ nome do
aplicativo (e se é da Microsoft e se é identidade gerenciada); dos logins, só contagens e
datas. Nenhum nome de pessoa, e-mail ou IP existe nestes arquivos, e nenhum outro campo é lido.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from app.dominio import grafo_da_coleta as grafo
from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import (
    GRUPO_DO_GRAFO,
    Achado,
    Contagem,
    Elo,
    Identificador,
    LinhaIgnorada,
    Ponta,
    Valor,
)
from app.dominio.leitores.campos_da_linha import (
    Chave,
    contagem,
    data,
    identificadores,
    nome_comparavel,
    nome_valido,
    texto,
    verdadeiro,
)
from app.dominio.leitores.por_linha import LeitorPorLinha
from app.dominio.login import DIAS_DO_USO, LoginDaColeta
from app.dominio.uso import MAIOR_CONTAGEM

FONTE = "entra"
PERIODO_PADRAO = 30
#: O `tipo` do service principal que é a identidade gerenciada de um recurso da Azure.
IDENTIDADE_GERENCIADA = "ManagedIdentity"
#: O motivo da linha de login ignorada (frase fixa do relatório).
LOGIN_SEM_APLICATIVO = "Login sem nome do aplicativo"

_GUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

def _app_id(campos: Mapping[str, str]) -> str:
    valor = texto(campos, "appId")
    if not valor or not _GUID.fullmatch(valor):
        raise RegraViolada("O `appId` está vazio ou não é um GUID.")
    return valor.lower()


def _nome(campos: Mapping[str, str], coluna: str) -> str:
    return nome_valido(texto(campos, coluna), coluna)


@dataclass(frozen=True)
class PrincipalLido:
    """Um aplicativo do Entra ID (service principal): `appId`, nome, se é da Microsoft e se é
    identidade gerenciada (a de um recurso da Azure, que tem o nome do recurso)."""

    app_id: str
    nome: str
    da_microsoft: bool
    identidade_gerenciada: bool = False

    @staticmethod
    def chaves_do_app(app_id: str) -> tuple[Chave, ...]:
        """A chave técnica de um aplicativo (identificador, `appId`), de qualquer arquivo."""
        return (("entra_app_id", app_id),)

    def chaves(self) -> tuple[Chave, ...]:
        """A chave técnica do aplicativo (identificador, `appId`)."""
        return self.chaves_do_app(self.app_id)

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
        identidade_gerenciada=texto(campos, "tipo") == IDENTIDADE_GERENCIADA,
    )


@dataclass(frozen=True)
class LoginsLidos:
    """Os logins de um aplicativo no período (sucesso, falha), pelo nome do aplicativo."""

    nome_do_app: str
    sucesso: int | None
    falha: int | None
    periodo_dias: int


_PERIODO = re.compile(r"(?:d|p)?\s*(\d{1,3})\s*(?:d|dias?|days?)?")
#: Os dias no meio de um texto ("últimos 30 dias"): o número seguido da unidade.
_DIAS_NO_TEXTO = re.compile(r"(?<![\d-])(\d{1,3})\s*(?:dias?|days?|d)\b")


def periodo_em_dias(valor: str | None) -> int:
    """Os dias do período do relatório (janela, intervalo, prazo: "D30", "30", "últimos 30 dias").

    Vazio é 30. Até 90 dias: o login com sucesso no período diz "sim" ao uso em 90 dias. No
    texto por extenso, vale o único número seguido de "dias" (ou "d", "days").

    Raises:
        RegraViolada: outro formato, mais de um número, ou fora de 1 a 90 dias.
    """
    if not (valor or "").strip():
        return PERIODO_PADRAO
    limpo = valor.strip().lower()
    m = _PERIODO.fullmatch(limpo)
    if not m and len(re.findall(r"\d+", limpo)) == 1:
        m = _DIAS_NO_TEXTO.search(limpo)
    if not m or not 1 <= int(m[1]) <= DIAS_DO_USO:
        raise RegraViolada(f"O `periodo` precisa ser de 1 a {DIAS_DO_USO} dias (ex.: D30).")
    return int(m[1])


def chave_do_app(nome: str) -> str:
    """A chave opaca do aplicativo (resumo, hash do nome comparável): o nome não é guardado."""
    return hashlib.sha256(nome_comparavel(nome).encode("utf-8")).hexdigest()[:32]


def ler_logins(campos: Mapping[str, str]) -> LoginsLidos:
    """Lê uma linha do `entra_signins_por_aplicacao_30d` (logins com sucesso e com falha).

    Raises:
        LinhaIgnorada: sem o nome do aplicativo (não há a quem dar o login).
        RegraViolada: nome com e-mail ou IP, sem as duas contagens, contagem que não é
            inteira ou período fora do formato.
    """
    sucesso = contagem(campos, "signInsComSucesso")
    falha = contagem(campos, "signInsComFalha")
    if sucesso is None and falha is None:
        raise RegraViolada("A linha veio sem `signInsComSucesso` nem `signInsComFalha`.")
    periodo = periodo_em_dias(texto(campos, "periodo"))
    # Só a linha certa no resto é ignorada por não ter o nome.
    if texto(campos, "appDisplayName") is None:
        raise LinhaIgnorada(LOGIN_SEM_APLICATIVO)
    return LoginsLidos(
        nome_do_app=chave_do_app(_nome(campos, "appDisplayName")),
        sucesso=sucesso,
        falha=falha,
        periodo_dias=periodo,
    )


@dataclass(frozen=True)
class UltimaAtividadeLida:
    """O último login de um aplicativo (`appId`); nulo quando o relatório não tem data."""

    app_id: str
    ultimo_login: date | None


def ler_ultima_atividade(campos: Mapping[str, str]) -> UltimaAtividadeLida:
    """Lê uma linha do `entra_sp_ultima_atividade` (último login, última atividade).

    Raises:
        RegraViolada: sem `appId` válido, ou `ultimoSignIn` que não é data.
    """
    return UltimaAtividadeLida(app_id=_app_id(campos), ultimo_login=data(campos, "ultimoSignIn"))


# -- o encaixe na importação bruta (contrato 1A, B1) --------------------------------------------

#: Os aplicativos casados pelo `appId`: o índice da coleta para os logins por nome (a chave
#: é o resumo do nome, `chave_do_app`).
GRUPO_APP = "app_entra"
#: O login do ativo: contagens e último login, uma linha por aplicativo (`entra|<app>`, e o
#: último login também por data); o aplicador junta as linhas de cada ativo.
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
    dados: dict[str, Valor] = {"periodo_dias": f"{lidos.periodo_dias:03d}"}
    for campo, n in (("sucesso", lidos.sucesso), ("falha", lidos.falha)):
        if n is not None:
            dados[campo] = n
    return dados


def _limitada(n: Valor | None) -> int | None:
    # A soma de vários aplicativos pode passar do que a coluna guarda: fica no teto.
    return min(n, MAIOR_CONTAGEM) if isinstance(n, int) else None


def login_dos_aplicativos(
    dados: Sequence[Mapping[str, Valor]], coletado_em: date
) -> LoginDaColeta:
    """O login do ativo (somado, juntado, consolidado) das linhas dos aplicativos dele.

    Sucesso e falha somam (sem nenhuma, ficam sem informação); o período é o maior; o último
    login é o mais recente que não passa da data da coleta (o depois dela é dado errado).
    """
    logins = [login_dos_dados(d) for d in dados]

    def _soma(campo: str) -> int | None:
        ns = [getattr(x, campo) for x in logins if getattr(x, campo) is not None]
        return min(sum(ns), MAIOR_CONTAGEM) if ns else None

    datas = [x.ultimo_login for x in logins if x.ultimo_login and x.ultimo_login <= coletado_em]
    return LoginDaColeta(
        periodo_dias=max(x.periodo_dias for x in logins),
        sucesso=_soma("sucesso"),
        falha=_soma("falha"),
        ultimo_login=max(datas, default=None),
    )


def login_dos_dados(dados: Mapping[str, Valor]) -> LoginDaColeta:
    """O login de volta (lido, restaurado, reconstruído) dos dados da área, para aplicar."""
    periodo = dados.get("periodo_dias")
    quando = dados.get("ultimo_login")
    return LoginDaColeta(
        periodo_dias=(
            int(periodo) if isinstance(periodo, str) and periodo.isdigit() else PERIODO_PADRAO
        ),
        sucesso=_limitada(dados.get("sucesso")),
        falha=_limitada(dados.get("falha")),
        ultimo_login=date.fromisoformat(quando) if isinstance(quando, str) and quando else None,
    )


def achados_do_aplicativo(linha: Mapping[str, str]) -> list[Achado | Contagem | Elo]:
    """Os achados do aplicativo (resultado, app casado, linha lida): `appId` e o nome.

    O grafo da coleta recebe o nome do `appId` e, da identidade gerenciada, o elo com o recurso
    do mesmo nome.
    """
    p = ler_principal(linha)
    sistema = p.nome_de_sistema()
    ponta = Ponta(
        identificadores(p.chaves()),
        nome=sistema[0] if sistema else None,
    )
    achados: list[Achado | Contagem | Elo] = [
        Achado(GRUPO_APP, chave_do_app(p.nome), ponta),
        Elo.do_nome(grafo.APP, p.app_id, p.nome),
    ]
    if p.identidade_gerenciada:
        achados.append(Elo(grafo.RECURSO, p.nome, grafo.APP, p.app_id))
    return achados


def achados_dos_logins(linha: Mapping[str, str]) -> list[Achado | Contagem]:
    """Os achados dos logins (resultado, sign-ins, linha lida), pelo nome do aplicativo."""
    lidos = ler_logins(linha)
    ponta = Ponta((Identificador(APP_DA_COLETA, lidos.nome_do_app),))
    chave = f"{CHAVE_LOGIN}|{lidos.nome_do_app}"
    return [Achado(GRUPO_LOGIN, chave, ponta, None, dados_dos_logins(lidos))]


def achados_da_ultima_atividade(linha: Mapping[str, str]) -> list[Achado | Contagem]:
    """Os achados do último login (resultado, última atividade, linha lida) pelo `appId`."""
    lida = ler_ultima_atividade(linha)
    if lida.ultimo_login is None:
        return [Contagem(SEM_DATA_DE_LOGIN)]
    ponta = Ponta(identificadores(PrincipalLido.chaves_do_app(lida.app_id)))
    dados: dict[str, Valor] = {"ultimo_login": lida.ultimo_login.isoformat()}
    # A data na chave: duas datas do mesmo aplicativo não se juntam antes de o aplicador
    # descartar a que passa da data da coleta.
    chave = f"{CHAVE_LOGIN}|{lida.app_id}|{dados['ultimo_login']}"
    return [Achado(GRUPO_LOGIN, chave, ponta, None, dados)]


#: tipo → leitor, para a lista da importação bruta (`LEITORES`). Os logins por nome são lidos
#: depois dos aplicativos da mesma importação: o nome casa por eles.
LEITORES_DO_ENTRA = {
    leitor.tipo: leitor
    for leitor in (
        LeitorPorLinha(
            "entra_service_principals",
            frozenset({GRUPO_APP, GRUPO_DO_GRAFO}),
            achados_do_aplicativo,
        ),
        LeitorPorLinha(
            "entra_signins_por_aplicacao_30d",
            frozenset({GRUPO_LOGIN}),
            achados_dos_logins,
            depois_de=frozenset({"entra_service_principals"}),
        ),
        LeitorPorLinha(
            "entra_sp_ultima_atividade", frozenset({GRUPO_LOGIN}), achados_da_ultima_atividade
        ),
    )
}
