"""A tela "Ligações sem cadastro": os sistemas fora do inventário citados nas fichas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.dominio.fora_do_inventario import NOME_MAXIMO_DA_JUNCAO


class AtivoQueCita(BaseModel):
    """Um ativo que declarou ligação com o sistema de fora (quem cita, origem, declarante)."""

    id: UUID
    nome: str
    #: Nula quando o ativo não tem torre ou a torre está desativada (CA-415).
    torre: str | None
    #: Os sentidos distintos das ligações do ativo com o sistema; vazio nas antigas sem sentido.
    sentidos: list[Literal["recebe", "envia"]]


class SistemaForaDoInventarioSaida(BaseModel):
    """Um sistema citado nas ligações e ausente do inventário (não registrado, externo, órfão)."""

    #: O nome normalizado: identifica a linha.
    chave: str
    #: A grafia citada por mais ativos; no empate, a primeira em ordem alfabética.
    nome: str
    n_ativos: int
    ativos: list[AtivoQueCita]
    #: Os nomes que o superusuário juntou a este (CA-424); separar usa o `id` de cada um.
    juntados: list[NomeJuntado]


class NomeJuntado(BaseModel):
    """Um nome juntado ao principal da linha (mesmo sistema, agrupado, unido)."""

    #: O id da junção, para separar (`DELETE .../juncoes/{id}`).
    id: UUID
    chave: str
    #: A grafia citada por mais ativos com este nome.
    nome: str


class JuncaoEntrada(BaseModel):
    """O pedido de juntar um nome a um principal (mesmo sistema, agrupar, unir)."""

    nome: str = Field(
        max_length=NOME_MAXIMO_DA_JUNCAO, description="O nome a juntar, como aparece na tela."
    )
    principal: str = Field(
        max_length=NOME_MAXIMO_DA_JUNCAO,
        description="O nome principal do grupo, como aparece na tela.",
    )


class JuncaoSaida(BaseModel):
    """A junção gravada: os nomes normalizados e quando (mesmo sistema, decisão, agrupamento)."""

    id: UUID
    #: Os dois normalizados.
    nome: str
    principal: str
    decidido_em: datetime
