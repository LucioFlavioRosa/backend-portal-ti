"""A tela "Ligações sem cadastro": os sistemas fora do inventário citados nas fichas."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class AtivoQueCita(BaseModel):
    """Um ativo que declarou ligação com o sistema fora do inventário (quem cita, origem, declarante)."""

    id: UUID
    nome: str
    #: Nula quando o ativo não tem torre ou a torre está desativada (CA-415).
    torre: str | None
    #: Os sentidos distintos das ligações do ativo com o sistema; vazio nas antigas sem sentido.
    sentidos: list[Literal["recebe", "envia"]]


class SistemaForaDoInventarioSaida(BaseModel):
    """Um sistema citado em ligações e que não é ativo do inventário (não registrado, externo, citado)."""

    #: O nome normalizado: identifica a linha.
    chave: str
    #: A grafia citada por mais ativos; no empate, a primeira em ordem alfabética.
    nome: str
    n_ativos: int
    ativos: list[AtivoQueCita]
