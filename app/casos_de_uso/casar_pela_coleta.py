"""Casar a ponta pelo que já casou na mesma importação (recurso da Azure, aplicativo do Entra).

Os arquivos de ligação e de login citam o recurso pelo nome (o alvo de uma chamada, a fábrica
de dados) ou o aplicativo pelo nome de exibição. Esses nomes não são identificador técnico:
casam porque o arquivo de recursos ou de aplicativos da mesma coleta já os casou com um ativo,
e o que casou está na área do resultado. Nome que não casou não está lá (nada de linha sem
correspondência é guardado), e por isso a ponta dele também não casa.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import ResultadoDaImportacao
from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import Casador, Casamento, Ponta
from app.dominio.leitores.azure import GRUPO_RECURSO, RECURSO_DA_COLETA
from app.dominio.leitores.entra import APP_DA_COLETA, GRUPO_APP
from app.dominio.leitores.indice_da_coleta import IndiceDaColeta, NoIndice

TIPOS_DA_COLETA = frozenset({RECURSO_DA_COLETA, APP_DA_COLETA})
#: Nomes casados numa importação, no máximo: o índice fica na memória durante a parte.
MAIOR_INDICE = 200_000


def carregar_indice(sessao: Session, importacao_id: UUID) -> IndiceDaColeta:
    """Lê da área do resultado os recursos e aplicativos que já casaram nesta importação.

    Returns:
        O índice nome → ativos (recurso da Azure pelo nome, aplicativo pelo nome normalizado).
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
        if grupo == GRUPO_APP:
            indice.guardar_app(chave, str(ativo_id))
        elif nome:
            indice.guardar_recurso(nome, str(ativo_id))
    return indice


class CasadorPelaColeta:
    """Casa primeiro pelo nome já casado na coleta; o resto vai ao casador da importação (1B).

    Args:
        interno: o casador por identificador técnico e nome parecido.
        importacao_id: a importação cuja área serve de índice; lida na primeira ponta que pede.
    """

    def __init__(self, sessao: Session, interno: Casador, importacao_id: UUID) -> None:
        self._sessao = sessao
        self._interno = interno
        self._importacao_id = importacao_id
        self._indice: IndiceDaColeta | None = None

    def _do_indice(self) -> IndiceDaColeta:
        if self._indice is None:
            self._indice = carregar_indice(self._sessao, self._importacao_id)
        return self._indice

    def casar(self, ponta: Ponta) -> Casamento:
        """O ativo da ponta (identificador, nome na coleta, nome parecido) e como casou."""
        # Todos os nomes da ponta contam: dois deles em ativos diferentes não escolhem um.
        ativos: set[str] = set()
        for i in ponta.identificadores:
            if i.tipo not in TIPOS_DA_COLETA:
                continue
            indice = self._do_indice()
            if i.tipo == RECURSO_DA_COLETA:
                no_indice, ativo = indice.ativo_do_recurso(i.valor)
            else:
                no_indice, ativo = indice.ativo_do_app(i.valor)
            if no_indice is NoIndice.VARIOS:
                return Casamento(None, "compartilhado")
            if ativo is not None:
                ativos.add(ativo)
        if len(ativos) > 1:
            return Casamento(None, "compartilhado")
        if ativos:
            return Casamento(UUID(ativos.pop()), "identificador")
        reais = tuple(i for i in ponta.identificadores if i.tipo not in TIPOS_DA_COLETA)
        if not reais:
            return Casamento(None, "sem_correspondencia")
        return self._interno.casar(Ponta(reais, ponta.nome))
