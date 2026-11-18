"""Identificadores técnicos do ativo (varreduras na plataforma, V1). Sem banco.

O formato de cada tipo fica no dicionário `tipo_de_identificador`; aqui só se aplica a regex.
A comparação é sobre o valor normalizado: sem espaços nas pontas e em minúsculas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.dominio.erros import RegraViolada

TIPO_OUTRO = "outro"
JA_ESTA_NO_ATIVO = "Este identificador já está no ativo."


@dataclass(frozen=True)
class TipoDeIdentificador:
    codigo: str
    rotulo: str
    formato: str
    exemplo: str


def normalizar(valor: str) -> str:
    return valor.strip().lower()


def conferir(tipo: TipoDeIdentificador, valor: str, observacao: str | None) -> str:
    """Devolve o valor sem espaços nas pontas, ou recusa com o exemplo do tipo."""
    limpo = valor.strip()
    if not limpo or not re.fullmatch(tipo.formato, limpo):
        raise RegraViolada(f"Use o formato de {tipo.rotulo}, como {tipo.exemplo}.")
    if tipo.codigo == TIPO_OUTRO and not (observacao or "").strip():
        raise RegraViolada("Diga, na observação, de onde vem este identificador.")
    return limpo


def rotulo_curto(tipo: TipoDeIdentificador) -> str:
    """A ferramenta, para o histórico: "Entra ID" de "Entra ID · ID do aplicativo (appId)"."""
    return tipo.rotulo.split(" · ", 1)[0]
