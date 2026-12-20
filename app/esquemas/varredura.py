"""Sugestão da varredura (V2): o que a ficha mostra e o que as ações recebem."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

AlvoDaVarredura = Literal["resposta", "hospedagem", "tecnologia", "dependencia", "identificador"]


class VarreduraSaida(BaseModel):
    """A tela mostra "Da varredura · Entra ID · 10/11/2026" e a evidência ao passar o mouse."""

    fonte: str
    em: date
    evidencia: str | None = None


class ItemDaVarredura(BaseModel):
    """`ref` é o `pergunta_id`, o `tecnologia_id`, o `id` da dependência ou o da sugestão de
    identificador."""

    alvo: AlvoDaVarredura
    ref: str = Field(min_length=1, max_length=200)


class ConfirmacaoEntrada(BaseModel):
    versao: int
    itens: list[ItemDaVarredura] = Field(default_factory=list, max_length=500)
    todos: bool = False

    @model_validator(mode="after")
    def _um_ou_outro(self) -> ConfirmacaoEntrada:
        if self.todos == bool(self.itens):
            raise ValueError("Envie os itens a confirmar ou `todos: true`, um dos dois.")
        return self


class DescarteEntrada(BaseModel):
    versao: int
    itens: list[ItemDaVarredura] = Field(min_length=1, max_length=500)


class AConfirmarSaida(BaseModel):
    respostas: int = 0
    hospedagem: int = 0
    tecnologias: int = 0
    dependencias: int = 0
    total: int = 0
