"""Saída da fila e do pedido de reclassificação."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class ItemDaFila(BaseModel):
    id: UUID
    nome: str
    torre_id: str | None
    situacao: str
    motivo: str | None


class DecisaoEntrada(BaseModel):
    aprovar: bool
    motivo: str | None = None


class PedidoDeReclassificacaoSaida(BaseModel):
    id: UUID
    ativo_id: UUID
    ativo_nome: str
    situacao: str
    natureza: str | None
    natureza_antes: str | None
    modelo_gestao: str
    gestao_antes: str | None
    profundidade: str
    profundidade_antes: str | None
    justificativa: str
    divergencia_id: str | None
    pedido_por: str | None
    pedido_em: datetime
    decidido_por: str | None
    decidido_em: datetime | None
    motivo_da_decisao: str | None
    #: Quem pediu não decide: a tela esconde, e a escrita recusa de qualquer forma.
    pode_decidir: bool
    #: Para a tela dizer por que não decide: o próprio pedido ou fora do escopo (ajustes, C1).
    pedido_por_mim: bool = False
