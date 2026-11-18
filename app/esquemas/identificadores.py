"""Identificadores técnicos do ativo (varreduras na plataforma, V1)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class TipoDeIdentificadorSaida(BaseModel):
    codigo: str
    rotulo: str
    exemplo: str


class IdentificadorEntrada(BaseModel):
    tipo: str
    valor: str
    observacao: str | None = None


class OutroAtivo(BaseModel):
    id: UUID
    nome: str


class IdentificadorSaida(BaseModel):
    id: UUID
    tipo: str
    rotulo: str
    valor: str
    observacao: str | None
    criado_em: datetime
    #: Grupo de recursos compartilhado: o mesmo identificador em outros ativos (aviso).
    outros_ativos: list[OutroAtivo]


class AvisoDeIdentificador(BaseModel):
    ativo_id: UUID
    nome: str


class IdentificadorCriado(IdentificadorSaida):
    avisos: list[AvisoDeIdentificador]


class LinhaDoMapaDeIdentificadores(BaseModel):
    """O mapa que alimenta a próxima conciliação."""

    ativo_id: UUID
    codigo: str
    nome: str
    tipo: str
    valor: str