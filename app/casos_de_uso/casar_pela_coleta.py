"""Casar a ponta pelo que já casou na mesma importação (recurso da Azure, aplicativo do Entra).

Os arquivos de ligação e de login citam o recurso pelo nome (o alvo de uma chamada, a fábrica
de dados) ou o aplicativo pelo nome de exibição. Esses nomes não são identificador técnico:
casam porque o arquivo de recursos ou de aplicativos da mesma coleta já os casou com um ativo,
e o que casou está na área do resultado. Nome que não casou não está lá (nada de linha sem
correspondência é guardado), e por isso a ponta dele também não casa. O recurso ou aplicativo
que só casa por sugestão está no índice da guarda: a ponta que o cita fica pendente.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import DadoDaSugestao, ResultadoDaImportacao
from app.casos_de_uso.dados_da_sugestao import INDICE
from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import Casador, Casamento, Ponta, Valor
from app.dominio.leitores.azure import GRUPO_RECURSO, RECURSO_DA_COLETA
from app.dominio.leitores.campos_da_linha import nome_comparavel
from app.dominio.leitores.entra import APP_DA_COLETA, GRUPO_APP
from app.dominio.leitores.indice_da_coleta import (
    IndiceDaColeta,
    NoIndice,
    pendentes_distintos,
)

TIPOS_DA_COLETA = frozenset({RECURSO_DA_COLETA, APP_DA_COLETA})
#: Os grupos dos achados que formam o índice da coleta (recursos e aplicativos).
GRUPOS_DO_INDICE = frozenset({GRUPO_RECURSO, GRUPO_APP})
#: Nomes casados numa importação, no máximo: o índice fica na memória durante a parte.
MAIOR_INDICE = 200_000
#: Identificadores pendentes de uma ponta pelo nome, no máximo: cada linha guardada os repete.
MAIS_CHAVES_NA_PONTA = 20


def nome_no_indice(grupo: str, chave: str, nome: Valor | None) -> str | None:
    """O nome que acha o recurso ou o aplicativo no índice (procura, busca, chave, nome).

    O recurso, pelo nome dele, comparável (sem caixa, espaços juntados); o aplicativo, pela
    chave do achado (o resumo do nome).

    Args:
        grupo: o grupo do achado (recurso da Azure ou aplicativo do Entra ID).
        chave: a chave do achado na área; `nome`, o nome do recurso nos dados dele.
    """
    if grupo == GRUPO_APP:
        return chave
    return nome_comparavel(str(nome)) if nome else None


def carregar_indice(sessao: Session, importacao_id: UUID) -> IndiceDaColeta:
    """Lê os recursos e aplicativos que já casaram nesta importação, e os que esperam sugestão.

    Os casados vêm da área do resultado; os que só casam por sugestão, do índice da guarda,
    que tem o mesmo teto da guarda.

    Returns:
        O índice nome → ativos (recurso da Azure pelo nome, aplicativo pelo nome normalizado),
        e nome → identificadores pendentes.
    Raises:
        RegraViolada: a importação casou mais de `MAIOR_INDICE` recursos e aplicativos.
    """
    indice = IndiceDaColeta()
    linhas = sessao.execute(
        select(
            ResultadoDaImportacao.ativo_id,
            ResultadoDaImportacao.grupo,
            ResultadoDaImportacao.chave,
            ResultadoDaImportacao.contagens["nome"].astext,
        ).where(
            ResultadoDaImportacao.importacao_id == importacao_id,
            ResultadoDaImportacao.grupo.in_((GRUPO_RECURSO, GRUPO_APP)),
        )
        .limit(MAIOR_INDICE + 1)
    ).all()
    if len(linhas) > MAIOR_INDICE:
        raise RegraViolada(
            f"A importação casou mais de {MAIOR_INDICE} recursos e aplicativos: divida a pasta."
        )
    for ativo_id, grupo, chave, nome in linhas:
        procura = nome_no_indice(grupo, chave, nome)
        if procura is None:
            continue
        if grupo == GRUPO_APP:
            indice.guardar_app(procura, str(ativo_id))
        else:
            indice.guardar_recurso(procura, str(ativo_id))
    for grupo, chave, chaves in sessao.execute(
        select(DadoDaSugestao.grupo, DadoDaSugestao.chave, DadoDaSugestao.chaves_da_ponta).where(
            DadoDaSugestao.importacao_id == importacao_id, DadoDaSugestao.papel == INDICE
        )
    ):
        indice.guardar_pendente(app=grupo == GRUPO_APP, nome=chave, chaves=chaves)
    return indice


class Podas(Protocol):
    """Quantas podas a guarda da parte já fez (poda, versão, invalidar o índice)."""

    podas: int


class CasadorPelaColeta:
    """Casa primeiro pelo nome já casado na coleta; o resto vai ao casador da importação (1B).

    Args:
        interno: o casador por identificador técnico e nome parecido.
        importacao_id: a importação cuja área serve de índice; lida na primeira ponta que pede.
        guarda: a guarda da parte; depois de uma poda dela, o índice é lido de novo, para o nome
            cujo índice saiu não guardar mais nada.
    """

    def __init__(
        self,
        sessao: Session,
        interno: Casador,
        importacao_id: UUID,
        guarda: Podas,
    ) -> None:
        self._sessao = sessao
        self._interno = interno
        self._importacao_id = importacao_id
        self._guarda = guarda
        self._indice: IndiceDaColeta | None = None
        self._lido_na_poda = 0

    def _do_indice(self) -> IndiceDaColeta:
        if self._indice is None or self._guarda.podas != self._lido_na_poda:
            self._indice = carregar_indice(self._sessao, self._importacao_id)
            self._lido_na_poda = self._guarda.podas
        return self._indice

    def casar(self, ponta: Ponta) -> Casamento:
        """O ativo da ponta (identificador, nome na coleta, nome parecido) e como casou."""
        # Todos os nomes da ponta contam: dois deles em ativos diferentes não escolhem um.
        ativos: set[str] = set()
        pendentes: list[frozenset[str]] = []
        for i in ponta.identificadores:
            if i.tipo not in TIPOS_DA_COLETA:
                continue
            indice = self._do_indice()
            app = i.tipo == APP_DA_COLETA
            if app:
                no_indice, ativo = indice.ativo_do_app(i.valor)
            else:
                no_indice, ativo = indice.ativo_do_recurso(i.valor)
            if no_indice is NoIndice.VARIOS:
                return Casamento(None, "compartilhado")
            if ativo is not None:
                ativos.add(ativo)
            else:
                pendentes += indice.pendentes(app=app, nome=i.valor)
        if len(ativos) > 1:
            return Casamento(None, "compartilhado")
        if ativos:
            # O nome casado vence o mesmo nome que só casa por sugestão.
            return Casamento(UUID(ativos.pop()), "identificador")
        reais = tuple(i for i in ponta.identificadores if i.tipo not in TIPOS_DA_COLETA)
        if reais:
            return self._interno.casar(Ponta(reais, ponta.nome))
        distintos = pendentes_distintos(pendentes)
        if len(distintos) > 1 or any(len(d) > MAIS_CHAVES_NA_PONTA for d in distintos):
            # Recursos (ou aplicativos) distintos com o nome: confirmar um não decide o outro.
            # Um só com chaves demais (o mesmo nome em muitos grupos) também não se guarda.
            return Casamento(None, "compartilhado")
        if distintos:
            # A ponta espera a sugestão do recurso ou do aplicativo; no relatório conta sem
            # correspondência.
            return Casamento(None, "sem_correspondencia", tuple(sorted(distintos[0])))
        return Casamento(None, "sem_correspondencia")