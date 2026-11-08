"""Entrada e saída do grupo do Entra ID no portal."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class MembroSaida(BaseModel):
    oid: str
    nome: str
    email: str
    #: Já está no cadastro de pessoas: pode ser escolhido como responsável.
    pessoa_id: UUID | None
    #: Já existe como usuário do portal, tenha entrado ou não.
    usuario_id: UUID | None
    #: Tem papel concedido: entra no portal.
    tem_acesso: bool


class PessoasDoDiretorio(BaseModel):
    #: Nulo cadastra todos os membros do grupo.
    oids: list[str] | None = Field(default=None, max_length=1000)


class PessoasCadastradas(BaseModel):
    novas: int
    ja_havia: int


class AcessoDoDiretorio(BaseModel):
    oid: str = Field(min_length=1, max_length=200)


class UsuarioPreparado(BaseModel):
    #: Para seguir com `PUT /api/acessos/{id}`.
    usuario_id: UUID
