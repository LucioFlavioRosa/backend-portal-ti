"""Identificadores técnicos do ativo (varreduras na plataforma, V1)."""

from __future__ import annotations

from datetime import date, datetime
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


class SugestaoDeIdentificadorSaida(BaseModel):
    """Identificador parecido que a varredura achou: a ficha pergunta "É ele?" a quem edita."""

    #: O `ref` para confirmar ou descartar (`alvo: "identificador"`).
    id: UUID
    tipo: str
    rotulo: str
    #: O que vira identificador técnico ao confirmar.
    valor: str
    #: O nome de sistema que pareceu com o do ativo (aplicativo, catálogo, rótulo).
    nome_na_varredura: str
    fonte: str
    coletado_em: date
    #: 0 a 1, duas casas (`pg_trgm`).
    semelhanca: float
    texto: str


class LinhaDoMapaDeIdentificadores(BaseModel):
    """O mapa que alimenta a próxima conciliação."""

    ativo_id: UUID
    codigo: str
    nome: str
    tipo: str
    valor: str
