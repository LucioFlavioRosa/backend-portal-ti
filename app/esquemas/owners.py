"""Entrada e saída da transição para o perfil Owner: a sugestão e a atribuição dos ativos."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

#: Por que o ativo entra na sugestão: a pessoa da conta é o responsável técnico, o de
#: negócio ou o Owner gravado no registro.
ComoResponde = Literal["tecnico", "negocio", "owner_do_registro"]


class AtivoDaSugestao(BaseModel):
    """Um ativo pelo qual a conta responde sem ter o perfil Owner."""

    id: UUID
    nome: str
    #: Um só por ativo, na ordem `owner_do_registro`, `tecnico`, `negocio`.
    como: ComoResponde


class SugestaoDeOwner(BaseModel):
    """Uma conta que responde por ativos e ainda não tem o perfil Owner nem Superusuário."""

    usuario_id: UUID
    nome: str
    email: str
    #: O código do perfil de hoje; nulo é a conta sem perfil.
    perfil: str | None
    ativos: list[AtivoDaSugestao]


class AtivosDoOwnerEntrada(BaseModel):
    """Os ativos de que a conta passa a ser o Owner (`owner_id` = a pessoa dela)."""

    ativo_ids: list[UUID] = Field(min_length=1, max_length=500)
