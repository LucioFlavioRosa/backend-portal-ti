"""Entrada e saída das divergências e do selo."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel


class OpcaoDeCorrecaoSaida(BaseModel):
    id: str
    tipo: str
    rotulo: str
    patch: dict


class DivergenciaSaida(BaseModel):
    id: str
    camada: int
    titulo: str
    descricao: str
    fontes: list[str]
    assinatura: str
    opcoes_de_correcao: list[OpcaoDeCorrecaoSaida]
    #: Sempre falso: a correção que reclassifica vale na hora. Fica para o front em produção.
    aguardando_reclassificacao: bool = False


class ResolucaoEntrada(BaseModel):
    assinatura: str
    justificativa: str


class CorrecaoEntrada(BaseModel):
    opcao: str


class AprovadorSaida(BaseModel):
    nome: str | None
    papel: str
    #: A pessoa existe, mas não tem conta no portal: só a contingência aprova (P7).
    sem_acesso: bool


class SeloSaida(BaseModel):
    estado: str = "nunca"
    motivos: list[str] = []
    vence_em: date | None = None
    dias_para_vencer: int | None = None
    aprovado_por: str | None = None
    aprovado_em: datetime | None = None
    aprovador: AprovadorSaida
    meses_de_validade: int | None = None
    bloqueio: str | None = None
    pode_aprovar: bool = False
