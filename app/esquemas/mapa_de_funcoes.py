"""Entrada e saída do Mapa de funções editável: divisões, subdivisões e transferência."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.esquemas.organizacao import Nome, TextoOpcional

#: O nível da caixa no caminho da rota: divisão ou subdivisão.
Nivel = Literal["divisoes", "subdivisoes"]


class DivisaoNova(BaseModel):
    """Cadastra uma divisão do mapa pelo nome (bloco, nova divisão, grupo de funções)."""

    nome: Nome


class DivisaoEdicao(DivisaoNova):
    """Renomeia a divisão, com a versão lida (editar, corrigir o nome)."""

    versao: int


class SubdivisaoNova(BaseModel):
    """Cadastra uma subdivisão numa divisão (função de negócio nova, caixa do mapa)."""

    divisao_id: str
    nome: Nome
    #: A sub-área que agrupa caixas dentro da divisão; vazio é sem grupo.
    grupo: TextoOpcional


class SubdivisaoEdicao(SubdivisaoNova):
    """Renomeia a subdivisão ou a muda de divisão, com a versão lida (editar, mover)."""

    versao: int


class Transferencia(BaseModel):
    """Passa a ligação de um ativo da subdivisão do caminho para outra (transferir, trocar)."""

    ativo_id: UUID
    #: A subdivisão que fica com o ativo.
    destino_id: str


class SubdivisaoSaida(BaseModel):
    """Uma subdivisão do mapa, com quantos ativos se ligam a ela (função, caixa, contagem)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    divisao_id: str
    grupo: str | None
    nome: str
    #: Posição dentro da divisão.
    ordem: int
    versao: int
    #: Ativos distintos ligados por "Para que serve" ou pelo impacto, desativados inclusive.
    n_ativos: int = 0


class DivisaoSaida(BaseModel):
    """Uma divisão do mapa com as subdivisões na ordem (bloco, divisão, área)."""

    id: str
    nome: str
    #: O código que o mapa visual usa para posicionar a divisão; a nova usa o próprio id.
    area: str
    ordem: int
    versao: int
    subdivisoes: list[SubdivisaoSaida] = []


class MapaDeFuncoesSaida(BaseModel):
    """O mapa inteiro, na ordem da tela (divisões, subdivisões, catálogo de funções)."""

    divisoes: list[DivisaoSaida]


class AtivoNaSubdivisao(BaseModel):
    """Um ativo ligado à subdivisão e por qual ligação (para transferir antes de excluir)."""

    id: UUID
    nome: str
    #: O código da situação: `em-uso`, `desativado`...
    situacao: str
    #: Ligado por "Para que serve" (`ativo_funcao`).
    para_que_serve: bool
    #: Ligado pelo impacto de parada (`ativo_impacto_funcao`).
    impacto: bool
