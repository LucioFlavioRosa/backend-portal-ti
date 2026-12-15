"""Entrada e saída da organização."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, AliasChoices, BaseModel, ConfigDict, Field, StringConstraints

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


TextoOpcional = Annotated[
    str | None, Field(default=None, max_length=200), AfterValidator(_vazio_e_nulo)
]
Email = Annotated[str | None, Field(default=None), AfterValidator(_email_valido)]


def _email_exigido(valor: str) -> str:
    limpo = _email_valido(valor)
    if limpo is None:
        raise ValueError("Informe um e-mail válido, como nome@empresa.com.br.")
    return limpo


#: E-mail que o pedido tem de trazer (contato, endereço, responsável), com a mesma conferência.
EmailObrigatorio = Annotated[str, AfterValidator(_email_exigido)]


class TorreNova(BaseModel):
    """Cadastra uma torre pelo nome; o líder se define em `PUT /torres/{id}/lider`."""

    nome: Nome


class TorreEdicao(TorreNova):
    ativo: bool
    versao: int
    #: Marca a torre como a dos BPs (a marca sai de quem a tinha) ou a tira; sem ele, não muda.
    business_partners: bool | None = None


class N2Novo(BaseModel):
    torre_id: str
    nome: Nome
    owner: TextoOpcional


class N2Edicao(N2Novo):
    versao: int


class LiderDaTorreNovo(BaseModel):
    """Cadastra o líder da torre sem líder, uma pessoa do cadastro (novo líder, gestor)."""

    torre_id: str
    #: Obrigatório: sem ele, 422. O nome do líder é o da pessoa.
    pessoa_id: UUID | None = None
    #: Ignorado: o líder não é mais texto livre (CA-284).
    nome: str | None = None


class LiderDaTorreEdicao(BaseModel):
    """Renomeia um líder da torre, com a versão lida (editar, corrigir o nome)."""

    nome: Nome
    versao: int


class BusinessPartnerNovo(BaseModel):
    #: A área de negócio que o BP atende.
    nome: Nome
    owner: TextoOpcional


class LiderUnicoDaTorre(BaseModel):
    """Define o líder único da torre entre as pessoas (trocar, escolher, tirar o líder)."""

    #: A pessoa do cadastro; nulo tira o líder da torre.
    pessoa_id: UUID | None
    #: A versão da torre lida.
    versao: int


class LiderEdicao(BaseModel):
    nome: Nome
    cargo: TextoOpcional
    #: 0 enquanto ainda não há líder cadastrado.
    versao: int


class Movimento(BaseModel):
    direcao: Literal["anterior", "seguinte"]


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


class LiderDaTorreSaida(_DoBanco):
    """Devolve o líder da torre em vigor (líder, gestor, liderança), com a pessoa dele."""

    id: UUID
    torre_id: str
    #: O nome da pessoa; sem pessoa (nome ambíguo na 0051), o nome gravado.
    nome: str = Field(validation_alias=AliasChoices("nome_atual", "nome"))
    #: Nula só no líder antigo que a 0051 não ligou: sai no `relatorio_de_lideres`.
    pessoa_id: UUID | None = None
    ordem: int
    versao: int


class TorreSaida(_DoBanco):
    id: str
    nome: str
    #: O nome do líder da torre (o de `lideres`); nulo sem líder. O texto antigo não volta.
    lider: str | None
    ativo: bool
    ordem: int
    business_partners: bool
    versao: int
    n2: list[N2Saida] = []
    #: O líder da torre (0 ou 1 depois de `PUT /torres/{id}/lider`); o ativo o escolhe.
    lideres: list[LiderDaTorreSaida] = []


class TorreMarcada(BaseModel):
    """A torre que tem a marca de torre dos BPs hoje."""

    id: str
    nome: str


class TrocaDaTorreDosBps(BaseModel):
    """O que a troca da marca afeta, para a tela pedir confirmação (prévia)."""

    #: Ativos de outras torres cujo BP de negócio passa a ficar sem resposta.
    ativos_afetados: int
    #: A torre marcada hoje; nula quando nenhuma tem a marca.
    torre_atual: TorreMarcada | None


class SugestaoDePessoa(BaseModel):
    """Um nome para os campos de pessoa: da estrutura, dos responsáveis e das respostas."""

    nome: str
    email: str | None
    #: `pessoa`: do cadastro de pessoas; `acesso`: só tem conta no portal.
    origem: Literal["pessoa", "acesso"]
    #: Só de quem está no cadastro: é o que a ficha grava. A conta vai por nome e e-mail.
    pessoa_id: UUID | None = None
    #: O nome parece juntar mais de uma pessoa: a tela avisa, sem bloquear (C.3).
    parece_varias_pessoas: bool = False


class PessoaSaida(BaseModel):
    id: UUID
    nome: str
    email: str | None
    #: Se a pessoa já entrou no portal. O id do usuário não sai daqui: ninguém precisa dele.
    tem_acesso: bool
    versao: int


class OwnerDisponivel(BaseModel):
    """Uma pessoa que pode ser o Owner de um ativo: conta ativa com o perfil Owner."""

    #: O que o registro e a paisagem gravam em `owner_id`.
    pessoa_id: UUID
    nome: str
    email: str | None


class LiderSaida(_DoBanco):
    nome: str
    cargo: str | None
    versao: int


class OrganizacaoSaida(BaseModel):
    lider: LiderSaida | None
    #: Na ordem da página: as áreas da esquerda para a direita, e o grupo de BPs por último.
    torres: list[TorreSaida]
