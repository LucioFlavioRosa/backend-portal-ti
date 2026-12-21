"""Importação da varredura pela tela (U1): o que a tela recebe depois de simular ou aplicar."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, NonNegativeInt

TipoDoArquivo = Literal["sugestoes", "detalhes", "bruta"]
Situacao = Literal["recebendo", "simulada", "aplicada", "falhou"]


class ItemDoRelatorio(BaseModel):
    """Uma linha do relatório. Em sugestões, uma por linha do arquivo; em detalhes, uma por ativo
    e uma por linha rejeitada. A evidência nunca volta: a recusada pode trazer o que não deve."""

    tipo: Literal["linha", "ativo"]
    linha: int | None = None
    ativo: str = ""
    alvo: str = ""
    valor: str = ""
    fonte: str = ""
    coletado_em: date | None = None
    objetos: int | None = None
    resultado: str
    motivo: str = ""


class ResumoDoArquivo(BaseModel):
    """Conta o que um arquivo da importação bruta rendeu (totais, relatório, só números)."""

    nome: str
    fonte: str | None = None
    tipo: str | None = None
    situacao: str
    linhas: int
    casadas: int = 0
    por_nome_parecido: int = 0
    compartilhadas: int = 0
    sem_correspondencia: int = 0
    rejeitadas: int = 0
    #: Linhas que o portal descarta de propósito; não somam em `rejeitadas`.
    ignoradas: NonNegativeInt = 0
    #: As ignoradas por motivo (frase fixa do portal, sem valor da linha).
    ignoradas_por_motivo: dict[str, NonNegativeInt] = {}
    #: Contagens próprias do leitor (pessoa, ponta sem ativo…), por nome.
    outras: dict[str, int] = {}
    #: Falso enquanto o portal não lê este tipo: só contou as linhas.
    com_leitor: bool = False
    repetido_de: str | None = None
    motivo: str | None = None


class ResumoDaRodada(BaseModel):
    """As contagens. `por_resultado` é o que a tela mostra em destaque."""

    por_resultado: dict[str, int]
    #: Só em sugestões: alvo → resultado → quantas.
    por_alvo: dict[str, dict[str, int]] = {}
    ativos: int
    linhas_rejeitadas: int
    #: Só na bruta: a soma das `ignoradas` dos arquivos.
    linhas_ignoradas: NonNegativeInt = 0
    #: Só em detalhes: objetos dos ativos gravados ou previstos.
    objetos: int | None = None
    itens: list[ItemDoRelatorio]
    #: Quantos itens o relatório tem; `itens` traz até 2.000, o CSV traz todos.
    total_de_itens: int
    #: Só na bruta: as contagens de cada arquivo.
    por_arquivo: list[ResumoDoArquivo] = []
    #: Só na aplicação da bruta: o que cada grupo de resultado gravou.
    por_grupo: dict[str, dict[str, int]] = {}


class ImportacaoResumo(BaseModel):
    """Uma linha do histórico."""

    id: UUID
    tipo: TipoDoArquivo
    nome_do_arquivo: str
    tamanho: int
    linhas: int
    situacao: Situacao
    simulada_por: str
    simulada_em: datetime
    aplicada_por: str | None = None
    aplicada_em: datetime | None = None
    #: O resultado da aplicação, se houve; senão, o da simulação.
    por_resultado: dict[str, int]


class ImportacaoSaida(ImportacaoResumo):
    """A simulação e, depois de aplicar, também a aplicação."""

    simulacao: ResumoDaRodada
    aplicacao: ResumoDaRodada | None = None
    #: Quando a simulação deixa de valer para aplicar.
    aplicar_ate: datetime | None = None
