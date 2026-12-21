"""Aplicar a coleta da Azure e do Entra ID nos ativos casados (aplicadores, varreduras brutas).

Os aplicadores dos grupos da Azure e do Entra ID na importação bruta: rodam só ao aplicar,
dentro da trava dela, sobre o resultado já casado da simulação. Onde roda e ligações são
sugestões a confirmar; detalhes, login e uso por fonte são fotografias da coleta mais nova.
Nenhum ativo é criado e nenhuma resposta de gente é sobrescrita.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    DetalheDaVarredura,
    LoginDoAtivo,
    ResultadoDaImportacao,
)
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.casos_de_uso.importar_detalhes_da_varredura import gravar_coleta
from app.casos_de_uso.medir_uso import registrar_uso_da_fonte
from app.dominio.detalhes_da_varredura import Resultado as ResultadoDosDetalhes
from app.dominio.detalhes_da_varredura import decidir as decidir_a_coleta
from app.dominio.leitor_de_varredura import Valor
from app.dominio.leitores import azure, entra
from app.dominio.leitores.azure import RecursoLido
from app.dominio.login import LoginDaColeta
from app.dominio.uso import MAIOR_CONTAGEM, UsoDaFonte
from app.dominio.varredura import Resultado, Sugestao, rotulo_da_fonte

HOSPEDAGEM_DA_AZURE = "azure"
_MUDOU = (Resultado.SUGERIDA, Resultado.SUBSTITUIU)


class _Resultado(Protocol):
    """Uma linha da área do resultado (contrato 1A, B4)."""

    ativo_id: UUID
    chave: str
    outro_ativo_id: UUID | None
    fonte: str
    coletado_em: date
    contagens: Mapping[str, Valor]
    importacao_id: UUID | None


def _detalhe(ativo_id: UUID, r: RecursoLido, coletado_em: date) -> DetalheDaVarredura:
    return DetalheDaVarredura(
        ativo_id=ativo_id, fonte=azure.FONTE, coletado_em=coletado_em, **r.campos_do_detalhe()
    )


def _evento(sessao: Session, a: Ativo, em: date, sugestoes: int, divergencias: int) -> None:
    if sugestoes or divergencias:
        sv.registrar_evento_da_rodada(
            sessao, a, rotulo_da_fonte(azure.FONTE), em, sugestoes, divergencias
        )


def aplicar_recursos(
    sessao: Session, a: Ativo, recursos: list[RecursoLido], coletado_em: date
) -> tuple[ResultadoDosDetalhes, Resultado]:
    """Grava os recursos do ativo nos detalhes da Azure e sugere "Nuvem Aegea (Azure)".

    Returns:
        O resultado dos detalhes (gravado, igual, ignorado) e o da sugestão de onde roda.
    """
    detalhes, _ = gravar_coleta(
        sessao,
        a.id,
        azure.FONTE,
        coletado_em,
        [_detalhe(a.id, r, coletado_em) for r in recursos],
        gravar=True,
    )
    if detalhes is ResultadoDosDetalhes.IGNORADO:
        # A coleta é mais velha que a gravada: não sugere nada a partir dela.
        return detalhes, Resultado.IGUAL
    hospedagem = sv.sugerir_hospedagem(
        sessao,
        a,
        [HOSPEDAGEM_DA_AZURE],
        Sugestao(
            valor=HOSPEDAGEM_DA_AZURE,
            fonte=azure.FONTE,
            em=coletado_em,
            evidencia=azure.evidencia_da_hospedagem(recursos),
        ),
    )
    return detalhes, hospedagem


def aplicar_ligacao(
    sessao: Session, origem: Ativo, destino_id: UUID, evidencia: str, coletado_em: date
) -> Resultado:
    """Sugere a ligação de dados origem → destino, a confirmar, com a evidência da coleta.

    A mesma ligação já declarada fica igual; a descartada não volta (regras do V2).
    """
    return sv.sugerir_dependencia(
        sessao,
        origem,
        sv.DependenciaSugerida(tipo="dados", origem_id=origem.id, destino_id=destino_id),
        Sugestao(valor=str(destino_id), fonte=azure.FONTE, em=coletado_em, evidencia=evidencia),
    )


def _mesmo_login(atual: LoginDoAtivo, novo: LoginDaColeta, coletado_em: date) -> bool:
    return (
        atual.coletado_em,
        atual.periodo_dias,
        atual.sucesso,
        atual.falha,
        atual.ultimo_login,
    ) == (coletado_em, novo.periodo_dias, novo.sucesso, novo.falha, novo.ultimo_login)


def aplicar_login(
    sessao: Session,
    ativo_id: UUID,
    login: LoginDaColeta,
    coletado_em: date,
    importacao_id: UUID | None = None,
) -> ResultadoDosDetalhes:
    """Grava o login do ativo pelo Entra ID (sucesso, falha, último login) da coleta mais nova.

    A coleta mais nova substitui a anterior inteira; a mais antiga é ignorada; a mesma, igual.
    "Pessoas distintas" fica nulo: os arquivos do Entra ID não trazem.
    """
    if login.vazio():
        return ResultadoDosDetalhes.IGUAL
    atual = sessao.get(LoginDoAtivo, (ativo_id, entra.FONTE), with_for_update=True)
    resultado = decidir_a_coleta(
        atual.coletado_em if atual else None,
        coletado_em,
        igual=atual is not None and _mesmo_login(atual, login, coletado_em),
    )
    if resultado is not ResultadoDosDetalhes.GRAVADO:
        return resultado
    if atual is None:
        atual = LoginDoAtivo(ativo_id=ativo_id, fonte=entra.FONTE)
        sessao.add(atual)
    atual.periodo_dias = login.periodo_dias
    atual.sucesso, atual.falha = login.sucesso, login.falha
    atual.ultimo_login, atual.pessoas_distintas = login.ultimo_login, None
    atual.coletado_em, atual.importacao_id = coletado_em, importacao_id
    atual.atualizado_em = datetime.now(UTC)
    sessao.flush()
    return resultado


# -- os aplicadores dos grupos (contrato 1A, B4) ----------------------------------------------


def aplicar_grupo_de_recursos(
    sessao: Session, resultados: Iterable[_Resultado], _autor: object = None
) -> dict[str, int]:
    """Aplicador do grupo `recurso_azure`: detalhes e onde roda, um ativo por vez."""
    por_ativo: dict[UUID, list[_Resultado]] = defaultdict(list)
    for r in resultados:
        por_ativo[r.ativo_id].append(r)
    total: Counter = Counter()
    for ativo_id, linhas in por_ativo.items():
        a = sessao.get(Ativo, ativo_id)
        if a is None:
            total["ativo_nao_encontrado"] += 1
            continue
        # Só a fotografia mais nova: recurso de um arquivo de coleta mais velha não entra nela.
        coletado_em = max(r.coletado_em for r in linhas)
        recursos = [
            azure.recurso_dos_dados(r.contagens) for r in linhas if r.coletado_em == coletado_em
        ]
        detalhes, hospedagem = aplicar_recursos(sessao, a, recursos, coletado_em)
        total[f"detalhes_{detalhes}"] += 1
        total[f"hospedagem_{hospedagem}"] += 1
        _evento(
            sessao, a, coletado_em, int(hospedagem in _MUDOU),
            int(hospedagem is Resultado.DIVERGENCIA),
        )
    return dict(total)


def aplicar_grupo_de_ligacoes(
    sessao: Session, resultados: Iterable[_Resultado], _autor: object = None
) -> dict[str, int]:
    """Aplicador do grupo `ligacao_azure`: uma ligação a confirmar por par de ativos."""
    total: Counter = Counter()
    sugeridas: Counter = Counter()
    for r in resultados:
        origem = sessao.get(Ativo, r.ativo_id)
        if origem is None or r.outro_ativo_id is None:
            total["ativo_nao_encontrado"] += 1
            continue
        if r.outro_ativo_id == origem.id:
            # Dois recursos do mesmo ativo conversando: não é ligação entre ativos.
            total["ligacao_no_mesmo_ativo"] += 1
            continue
        evidencia = azure.evidencia_da_ligacao(r.contagens)
        resultado = aplicar_ligacao(sessao, origem, r.outro_ativo_id, evidencia, r.coletado_em)
        total[f"ligacao_{resultado}"] += 1
        sugeridas[(origem.id, r.coletado_em)] += resultado in _MUDOU
    for (ativo_id, em), n in sugeridas.items():
        _evento(sessao, sessao.get(Ativo, ativo_id), em, n, 0)
    return dict(total)


def _uso(
    sessao: Session, ativo_id: UUID, u: UsoDaFonte, total: Counter, importacao_id: UUID | None
) -> None:
    resultado = registrar_uso_da_fonte(sessao, ativo_id, u, importacao_id=importacao_id)
    total[f"uso_{resultado}"] += 1


def _chamadas_no_mesmo_ativo(sessao: Session, importacao_id: UUID | None) -> dict[UUID, int]:
    """As chamadas do App Insights entre dois recursos do mesmo ativo, na área da importação."""
    if importacao_id is None:
        return {}
    linhas = sessao.execute(
        select(ResultadoDaImportacao.ativo_id, ResultadoDaImportacao.contagens).where(
            ResultadoDaImportacao.importacao_id == importacao_id,
            ResultadoDaImportacao.grupo == azure.GRUPO_LIGACAO,
            ResultadoDaImportacao.ativo_id == ResultadoDaImportacao.outro_ativo_id,
        )
    )
    return {
        a: c["chamadas"] for a, c in linhas if isinstance(c.get("chamadas"), int)
    }


def aplicar_grupo_de_uso(
    sessao: Session, resultados: Iterable[_Resultado], _autor: object = None
) -> dict[str, int]:
    """Aplicador do grupo `uso_azure`: chamadas em 30 dias só dizem "sim" (CA-466).

    As chamadas do ativo são as que ele fez mais as que recebeu; a de um recurso do ativo a
    outro do mesmo ativo aparece dos dois lados e conta uma vez só. Os arquivos da Azure de uma
    importação são da mesma coleta: a data é uma só.
    """
    total: Counter = Counter()
    chamadas: dict[UUID, int] = defaultdict(int)
    linha: dict[UUID, _Resultado] = {}
    importacao_id: UUID | None = None
    for r in resultados:
        importacao_id = r.importacao_id
        n = r.contagens.get("chamadas")
        if isinstance(n, int):
            chamadas[r.ativo_id] += n
            linha[r.ativo_id] = r
    for ativo_id, n in _chamadas_no_mesmo_ativo(sessao, importacao_id).items():
        if ativo_id in chamadas:
            chamadas[ativo_id] -= n
    for ativo_id, n in chamadas.items():
        if n > 0:
            uso = UsoDaFonte(azure.FONTE, True, min(n, MAIOR_CONTAGEM), linha[ativo_id].coletado_em)
            _uso(sessao, ativo_id, uso, total, importacao_id)
    return dict(total)


def aplicar_grupo_de_login(
    sessao: Session, resultados: Iterable[_Resultado], _autor: object = None
) -> dict[str, int]:
    """Aplicador do grupo `login_entra`: o login do ativo e o uso do Entra em 90 dias.

    As linhas vêm uma por aplicativo; os do mesmo ativo se juntam (`login_dos_aplicativos`).
    Os arquivos do Entra de uma importação são da mesma coleta: a data é uma só.
    """
    total: Counter = Counter()
    por_ativo: dict[UUID, list[_Resultado]] = defaultdict(list)
    for r in resultados:
        por_ativo[r.ativo_id].append(r)
    for ativo_id, linhas in por_ativo.items():
        coletado_em = max(r.coletado_em for r in linhas)
        login = entra.login_dos_aplicativos(
            [r.contagens for r in linhas if r.coletado_em == coletado_em], coletado_em
        )
        importacao_id = linhas[0].importacao_id
        resultado = aplicar_login(sessao, ativo_id, login, coletado_em, importacao_id)
        total[f"login_{resultado}"] += 1
        if resultado is ResultadoDosDetalhes.IGNORADO:
            continue
        sim = login.com_atividade_90d(coletado_em)
        if sim is not None:
            uso = UsoDaFonte(entra.FONTE, sim, login.sucesso, coletado_em)
            _uso(sessao, ativo_id, uso, total, importacao_id)
    return dict(total)


def aplicar_grupo_de_aplicativos(
    _sessao: Session, resultados: Iterable[_Resultado], _autor: object = None
) -> dict[str, int]:
    """Aplicador do grupo `app_entra`: o índice da coleta não grava nada na ficha."""
    return {"aplicativos_casados": sum(1 for _ in resultados)}


#: grupo → aplicador, para a lista da importação bruta (`APLICADORES`).
APLICADORES_DA_AZURE_E_DO_ENTRA = {
    azure.GRUPO_RECURSO: aplicar_grupo_de_recursos,
    azure.GRUPO_LIGACAO: aplicar_grupo_de_ligacoes,
    azure.GRUPO_USO: aplicar_grupo_de_uso,
    entra.GRUPO_LOGIN: aplicar_grupo_de_login,
    entra.GRUPO_APP: aplicar_grupo_de_aplicativos,
}
