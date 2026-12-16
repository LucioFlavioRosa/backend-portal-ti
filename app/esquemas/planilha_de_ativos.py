"""Planilha de ativos: o que a tela recebe depois de simular ou aplicar, e o histórico."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

AcaoDaLinha = Literal["atualiza", "cria", "sem_mudanca", "recusada"]


class ItemDaPlanilhaSaida(BaseModel):
    """O que uma linha da planilha faz ou por que foi recusada."""

    linha: int
    codigo: str | None
    nome: str
    acao: AcaoDaLinha
    #: Os cabeçalhos das colunas que a linha muda.
    campos: list[str]
    motivo: str | None
    #: O que a linha trouxe e não gravou, sem recusá-la (perguntas ignoradas da linha nova).
    aviso: str | None = None


class ContagemDaPlanilha(BaseModel):
    atualiza: int
    cria: int
    sem_mudanca: int
    recusada: int


class ImportacaoDaPlanilhaSaida(BaseModel):
    """A simulação, ou a aplicação depois de aplicar: as contagens e uma linha por item."""

    id: UUID
    linhas: int
    resumo: ContagemDaPlanilha
    itens: list[ItemDaPlanilhaSaida]
    situacao: Literal["simulada", "aplicada"]
    #: Até quando a simulação vale para aplicar; nulo depois de aplicada.
    aplicar_ate: datetime | None = None


class ImportacaoDaPlanilhaResumo(BaseModel):
    """Uma linha do histórico das planilhas importadas."""

    id: UUID
    nome_do_arquivo: str
    tamanho: int
    linhas: int
    situacao: Literal["simulada", "aplicada"]
    simulada_por: str
    simulada_em: datetime
    aplicada_por: str | None = None
    aplicada_em: datetime | None = None
    #: A contagem da aplicação, se houve; senão, a da simulação.
    resumo: ContagemDaPlanilha
