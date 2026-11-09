"""Entrada e saída da organização."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

Nome = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]


def _vazio_e_nulo(valor: str | None) -> str | None:
    limpo = (valor or "").strip()
    return limpo or None


def _email_valido(valor: str | None) -> str | None:
    limpo = _vazio_e_nulo(valor)
    if limpo is not None and (len(limpo) > 254 or not _EMAIL.match(limpo)):
        raise ValueError("Informe um e-mail válido, como nome@empresa.com.br.")
    return limpo


def _sinonimos_limpos(valores: list[str]) -> list[str]:
    return list(dict.fromkeys(limpo for v in valores if (limpo := v.strip())))


TextoOpcional = Annotated[
    str | None, Field(default=None, max_length=200), AfterValidator(_vazio_e_nulo)
]
Email = Annotated[str | None, Field(default=None), AfterValidator(_email_valido)]
Sinonimos = Annotated[
    list[Annotated[str, StringConstraints(max_length=200)]],
    Field(default_factory=list, max_length=50),
    AfterValidator(_sinonimos_limpos),
]


class TorreNova(BaseModel):
    nome: Nome
    lider: TextoOpcional


class TorreEdicao(TorreNova):
    ativo: bool
    versao: int


class N2Novo(BaseModel):
    torre_id: str
    nome: Nome
    owner: TextoOpcional


class N2Edicao(N2Novo):
    versao: int


class BusinessPartnerNovo(BaseModel):
    #: A área de negócio que o BP atende.
    nome: Nome
    owner: TextoOpcional


class LiderEdicao(BaseModel):
    nome: Nome
    cargo: TextoOpcional
    #: 0 enquanto ainda não há líder cadastrado.
    versao: int


class Movimento(BaseModel):
    direcao: Literal["anterior", "seguinte"]


class AreaNova(BaseModel):
    nome: Nome
    sinonimos: Sinonimos


class AreaEdicao(AreaNova):
    versao: int


class PessoaNova(BaseModel):
    nome: Nome
    email: Email


class PessoaEdicao(PessoaNova):
    versao: int


class _DoBanco(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class N2Saida(_DoBanco):
    id: str
    torre_id: str
    nome: str
    owner: str | None
    ordem: int
    versao: int


class TorreSaida(_DoBanco):
    id: str
    nome: str
    lider: str | None
    ativo: bool
    ordem: int
    business_partners: bool
    versao: int
    n2: list[N2Saida] = []


class AreaSaida(_DoBanco):
    id: UUID
    nome: str
    sinonimos: list[str]
    versao: int


class SugestaoDePessoa(BaseModel):
    """Um nome para os campos de pessoa: da estrutura, dos responsáveis e das respostas."""

    nome: str
    email: str | None
    #: `pessoa`: do cadastro de pessoas; `acesso`: só tem conta no portal.
    origem: Literal["pessoa", "acesso"]
    #: Só de quem está no cadastro: é o que a ficha grava. A conta vai por nome e e-mail.
    pessoa_id: UUID | None = None


class PessoaSaida(BaseModel):
    id: UUID
    nome: str
    email: str | None
    #: Se a pessoa já entrou no portal. O id do usuário não sai daqui: ninguém precisa dele.
    tem_acesso: bool
    versao: int


class LiderSaida(_DoBanco):
    nome: str
    cargo: str | None
    versao: int


class OrganizacaoSaida(BaseModel):
    lider: LiderSaida | None
    #: Na ordem da página: as áreas da esquerda para a direita, e o grupo de BPs por último.
    torres: list[TorreSaida]
    areas: list[AreaSaida]
