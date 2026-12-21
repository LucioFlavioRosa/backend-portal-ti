"""Ler um campo da linha de uma varredura bruta (texto, contagem, data, nome). Sem banco.

As frases de recusa citam a coluna, nunca o valor: o valor de uma linha recusada não volta no
relatório.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import Identificador
from app.dominio.uso import MAIOR_CONTAGEM

_DATA_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_DATA_BR = re.compile(r"(\d{2})/(\d{2})/(\d{4})")

Chave = tuple[str, str]
"""(tipo de identificador técnico, valor): o que se procura em `ativo_identificador`."""


def identificadores(chaves: tuple[Chave, ...]) -> tuple[Identificador, ...]:
    """As chaves como identificadores da ponta (chave técnica, tipo e valor), na ordem."""
    return tuple(Identificador(tipo, valor) for tipo, valor in chaves)


def nome_comparavel(nome: str | None) -> str:
    """O nome para comparar (normalizado, sem caixa, espaços juntados): "A  b" vira "a b"."""
    return " ".join((nome or "").split()).lower()


def nome_valido(nome: str | None, coluna: str) -> str:
    """O nome de sistema da linha (recurso, aplicativo, rótulo), conferido.

    Raises:
        RegraViolada: vazio, acima de 500 caracteres, ou com e-mail ou IP (sem repetir o
            valor).
    """
    if not nome:
        raise RegraViolada(f"A linha veio sem `{coluna}`.")
    if len(nome) > 500:
        raise RegraViolada(f"`{coluna}` passa de 500 caracteres.")
    if motivo := motivo_de_contato(nome):
        raise RegraViolada(motivo)
    return nome


def texto(campos: Mapping[str, str], coluna: str) -> str | None:
    """O texto da coluna sem espaços nas pontas (célula, valor, campo); vazio vira nulo."""
    return (campos.get(coluna) or "").strip() or None


def contagem(campos: Mapping[str, str], coluna: str) -> int | None:
    """A contagem inteira da coluna (número, quantidade, total); vazio vira nulo.

    Aceita só algarismos ASCII, com ponto de milhar ou `.0` no fim (a planilha às vezes grava
    o número como decimal).

    Raises:
        RegraViolada: não é um inteiro de 0 a `MAIOR_CONTAGEM`.
    """
    valor = texto(campos, coluna)
    if valor is None:
        return None
    limpo = re.sub(r"\.0+$", "", valor)
    if re.fullmatch(r"[0-9]{1,3}(\.[0-9]{3})+", limpo):
        limpo = limpo.replace(".", "")
    if not re.fullmatch(r"[0-9]+", limpo) or int(limpo) > MAIOR_CONTAGEM:
        raise RegraViolada(f"`{coluna}` é um inteiro de 0 a {MAIOR_CONTAGEM}.")
    return int(limpo)


def data(campos: Mapping[str, str], coluna: str) -> date | None:
    """A data do começo da coluna (dia, data e hora, carimbo), em AAAA-MM-DD ou DD/MM/AAAA.

    A hora e o fuso que vierem depois são ignorados: só o dia é guardado.

    Raises:
        RegraViolada: o texto não começa por uma data válida.
    """
    valor = texto(campos, coluna)
    if valor is None:
        return None
    try:
        if m := _DATA_ISO.match(valor):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := _DATA_BR.match(valor):
            return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        pass
    raise RegraViolada(f"`{coluna}` precisa de uma data no formato AAAA-MM-DD.")


def verdadeiro(campos: Mapping[str, str], coluna: str) -> bool:
    """Se a coluna diz sim (True, true, sim, 1); qualquer outro valor é não."""
    return (texto(campos, coluna) or "").lower() in ("true", "sim", "1", "yes", "verdadeiro")
