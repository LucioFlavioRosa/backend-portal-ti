"""Uso medido (V3): o que a ficha mostra e o que a pessoa grava."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from app.dominio.uso import MAIOR_CONTAGEM


class UsoSaida(BaseModel):
    pessoas_que_usam: int | None
    acessos_30d: int | None
    sem_uso_90d: bool
    medido_em: date
    #: `declarada` ou `varredura`; com varredura, a `fonte`.
    origem: str
    fonte: str | None
    #: Medida há mais de 180 dias: a ficha mostra "medição antiga".
    antiga: bool
    versao: int


class UsoEdicao(BaseModel):
    """`versao` é a do uso; 0 quando ainda não há medição. Sem `medido_em`, vale hoje."""

    pessoas_que_usam: int | None = Field(default=None, ge=0, le=MAIOR_CONTAGEM)
    acessos_30d: int | None = Field(default=None, ge=0, le=MAIOR_CONTAGEM)
    sem_uso_90d: bool
    medido_em: date | None = None
    versao: int