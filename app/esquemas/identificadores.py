"""Identificadores técnicos do ativo (varreduras na plataforma, V1)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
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
    """Identificador que a varredura achou (nome parecido ou ligação entre fontes): a ficha
    pergunta "É ele?" a quem edita."""

    #: O `ref` para confirmar ou descartar (`alvo: "identificador"`).
    id: UUID
    tipo: str
    rotulo: str
    #: O que vira identificador técnico ao confirmar.
    valor: str
    #: O nome de sistema achado (aplicativo, catálogo, schema, rótulo).
    nome_na_varredura: str
    fonte: str
    coletado_em: date
    #: Por que se sugere: o nome parecido com o do ativo, ou a ligação, nas fontes, com um
    #: identificador já confirmado do ativo.
    motivo: Literal["nome_parecido", "ligacao_entre_fontes"]
    #: 0 a 1, duas casas (`pg_trgm`), no nome parecido; nulo na ligação entre fontes.
    semelhanca: float | None
    #: A pergunta pronta: a semelhança ou o caminho da ligação, só com nomes de sistema.
    texto: str
    #: Quantos dados da varredura estão guardados à espera desta sugestão (envio único): entram
    #: no ativo ao confirmar, sem um novo envio. 0 quando nada ficou guardado.
    dados_guardados: int = 0


class LinhaDoMapaDeIdentificadores(BaseModel):
    """O mapa que alimenta a próxima conciliação."""

    ativo_id: UUID
    codigo: str
    nome: str
    tipo: str
    valor: str
