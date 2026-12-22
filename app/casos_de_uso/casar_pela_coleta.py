"""Casar a ponta pelo que já casou na mesma importação (recurso da Azure, aplicativo do Entra).

Os arquivos de ligação e de login citam o recurso pelo nome (o alvo de uma chamada, a fábrica
de dados) ou o aplicativo pelo nome de exibição. Esses nomes não são identificador técnico:
casam porque o arquivo de recursos ou de aplicativos da mesma coleta já os casou com um ativo,
e o que casou está na área do resultado. Nome que não casou não está lá (nada de linha sem
correspondência é guardado), e por isso a ponta dele também não casa. O recurso ou aplicativo
que só casa por sugestão está no índice da guarda: a ponta que o cita fica pendente.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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

    def _procurar_os_nomes(self, ponta: Ponta) -> _NaColeta:
        """Procura cada nome da ponta entre os casados e os que esperam sugestão (índice)."""
        achado = _NaColeta()
        for i in ponta.identificadores:
            if i.tipo not in TIPOS_DA_COLETA:
                continue
            indice = self._do_indice()
            app = i.tipo == APP_DA_COLETA
            if app:
                no_indice, ativo = indice.ativo_do_app(i.valor)
            else:
                no_indice, ativo = indice.ativo_do_recurso(i.valor)
            achado.varios = achado.varios or no_indice is NoIndice.VARIOS
            if ativo is not None:
                achado.ativos.add(ativo)
            else:
                achado.somar_pendentes(indice.pendentes(app=app, nome=i.valor))
        return achado

    def casar(self, ponta: Ponta) -> Casamento:
        """O ativo da ponta (identificador, nome na coleta, nome parecido) e como casou."""
        # Todos os nomes da ponta contam: dois deles em ativos diferentes não escolhem um.
        achado = self._procurar_os_nomes(ponta)
        if achado.varios or len(achado.ativos) > 1:
            return Casamento(None, "compartilhado")
        if achado.ativos:
            # O nome casado vence o mesmo nome que só casa por sugestão.
            return Casamento(UUID(achado.ativos.pop()), "identificador")
        reais = tuple(i for i in ponta.identificadores if i.tipo not in TIPOS_DA_COLETA)
        if reais:
            return self._interno.casar(Ponta(reais, ponta.nome))
        return achado.pela_sugestao()


@dataclass
class _NaColeta:
    """O que os nomes de uma ponta acharam no índice da coleta (casados, pendentes, ambíguo)."""

    varios: bool = False
    ativos: set[str] = field(default_factory=set)
    pendentes: list[frozenset[str]] = field(default_factory=list)
    ambiguo: bool = False

    def somar_pendentes(self, do_nome: list[frozenset[str]]) -> None:
        """Junta os pendentes de um nome; recursos distintos com ele deixam a ponta ambígua."""
        # Confirmar um não decide o outro; um só com chaves demais (o mesmo nome em muitos
        # grupos) também não se guarda.
        if len(do_nome) > 1 or any(len(d) > MAIS_CHAVES_NA_PONTA for d in do_nome):
            self.ambiguo = True
        elif not self.ambiguo:
            self.pendentes += do_nome

    def pela_sugestao(self) -> Casamento:
        """A ponta que espera a sugestão do recurso ou aplicativo, a compartilhada, ou sem par.

        No relatório, a que espera conta sem correspondência.
        """
        distintos = [] if self.ambiguo else pendentes_distintos(self.pendentes)
        if self.ambiguo or len(distintos) > 1 or any(
            len(d) > MAIS_CHAVES_NA_PONTA for d in distintos
        ):
            return Casamento(None, "compartilhado")
        if distintos:
            return Casamento(None, "sem_correspondencia", tuple(sorted(distintos[0])))
        return Casamento(None, "sem_correspondencia")