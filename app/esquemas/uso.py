"""Uso medido (V3): o que a ficha mostra e o que a pessoa grava."""

from __future__ import annotations

from datetime import date
from typing import Literal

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


class LoginSaida(BaseModel):
    """O login do ativo pelo Entra ID (logins com sucesso e falha, último login), sem pessoa."""

    fonte: str
    #: A janela de `sucesso` e `falha`, em dias (30 no relatório de hoje).
    periodo_dias: int | None
    sucesso: int | None
    falha: int | None
    ultimo_login: date | None
    #: Sempre nulo hoje: os arquivos do Entra não trazem; a tela mostra "sem informação".
    pessoas_distintas: int | None
    coletado_em: date
class UsoDaFonteSaida(BaseModel):
    """O que uma fonte da varredura mediu: a ficha mostra "Databricks 04/11"."""

    fonte: str
    com_atividade_90d: bool
    #: A contagem da própria fonte (acessos, execuções, logins, fluxos), sem janela fixa.
    acessos: int | None
    coletado_em: date
    #: O ativo tem hoje identificador técnico desta plataforma.
    cobre: bool


class Uso90DiasSaida(BaseModel):
    """Usado nos últimos 90 dias, pelas fontes da varredura (§15.3): sim, não ou sem informação.

    `nao` só quando todas as fontes que cobrem o ativo têm coleta sem atividade.
    """

    situacao: Literal["sim", "nao", "sem_informacao"]
    fontes: list[UsoDaFonteSaida] = Field(default_factory=list)
    fontes_que_cobrem: list[str] = Field(default_factory=list)
    #: As que cobrem e ainda não têm coleta: são elas que impedem o "não".
    fontes_sem_coleta: list[str] = Field(default_factory=list)


class UsoEdicao(BaseModel):
    """`versao` é a do uso; 0 quando ainda não há medição. Sem `medido_em`, vale hoje."""

    pessoas_que_usam: int | None = Field(default=None, ge=0, le=MAIOR_CONTAGEM)
    acessos_30d: int | None = Field(default=None, ge=0, le=MAIOR_CONTAGEM)
    sem_uso_90d: bool
    medido_em: date | None = None
    versao: int