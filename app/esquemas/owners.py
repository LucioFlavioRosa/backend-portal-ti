"""Entrada e saída da transição para o perfil Owner: a sugestão e a atribuição dos ativos."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

#: Por que o ativo entra na sugestão: a pessoa da conta já está no campo Owner sem ter o
#: perfil (`owner_sem_perfil`), ou é o responsável técnico ou o de negócio.
ComoResponde = Literal["tecnico", "negocio", "owner_sem_perfil"]


class AtivoDaSugestao(BaseModel):
    """Um ativo da sugestão de Owner (ativo sugerido, responde por, motivo, transição)."""

    id: UUID
    nome: str
    #: Um só por ativo, na ordem `owner_sem_perfil`, `tecnico`, `negocio`.
    como: ComoResponde


class SugestaoDeOwner(BaseModel):
    """Uma conta que pode virar Owner (sugestão, candidato, transição, responsável sem perfil).

    Responde por ativos e ainda não tem o perfil Owner nem Superusuário; com o perfil pelo
    grupo do Entra, também a que já tem o perfil Owner e ainda não é a Owner desses ativos.
    """

    usuario_id: UUID
    nome: str
    email: str
    #: O código do perfil de hoje; nulo é a conta sem perfil.
    perfil: str | None
    ativos: list[AtivoDaSugestao]


class AtivosDoOwnerEntrada(BaseModel):
    """Os ativos a atribuir ao Owner (tornar Owner, atribuição, owner_id, transferir dono).

    De 1 a 500 ids; repetidos contam uma vez. Cada ativo recebe `owner_id` = a pessoa da conta.
    """

    ativo_ids: list[UUID] = Field(min_length=1, max_length=500)
