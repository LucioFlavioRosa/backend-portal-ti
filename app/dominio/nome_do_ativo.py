"""Identificação do ativo: o nome normalizado e o nome que parece tecnologia (§1 das regras)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from app.dominio.erros import RegraViolada
from app.dominio.limites_de_entrada import DESCRICAO_MAXIMA, exigir_ate

NOME_MINIMO = 2
NOME_MAXIMO = 200
DESCRICAO_MINIMA = 5
#: Em nome curto, basta conter o produto; em nome longo, seria coincidência.
PALAVRAS_DE_NOME_CURTO = 4
TAMANHO_MINIMO_AVALIADO = 3
MAXIMO_DE_ACHADOS = 4


@dataclass(frozen=True)
class ItemDoCatalogo:
    produto: str
    nome: str


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in decomposto if unicodedata.category(c) != "Mn")


def nome_normalizado(nome: str | None) -> str:
    """Sem acento, minúsculo, com espaços colapsados. É o que impede o nome duplicado."""
    return " ".join(_sem_acento(nome or "").lower().split())


def exigir_tamanho_da_identificacao(nome: str, descricao: str) -> None:
    """Recusa nome ou descrição acima do máximo (tamanho, limite, comprimento do registro).

    Vale nas duas etapas do registro: a conferência da identificação e o registro em si.

    Raises:
        RegraViolada: o nome ou o que ele faz passou do máximo.
    """
    exigir_ate(nome.strip(), NOME_MAXIMO, "O nome")
    exigir_ate(descricao.strip(), DESCRICAO_MAXIMA, "O que ele faz")


def conferir_identificacao(nome: str, descricao: str) -> None:
    """Confere nome e descrição do ativo novo (identificação, preenchimento, tamanho).

    Raises:
        RegraViolada: falta nome ou descrição, ou um deles passou do máximo.
    """
    if len(nome.strip()) < NOME_MINIMO or len(descricao.strip()) < DESCRICAO_MINIMA:
        raise RegraViolada("Preencha nome, o que ele faz e quem está registrando.")
    exigir_tamanho_da_identificacao(nome, descricao)


def parece_tecnologia(
    nome: str,
    *,
    termos: Iterable[str],
    palavras: Iterable[str],
    catalogo: Iterable[ItemDoCatalogo] = (),
    nomes_de_ativos: Iterable[str] = (),
) -> tuple[str, ...]:
    """As tecnologias que o nome lembra; vazio é "é nome de ativo".

    `termos` e `palavras` vêm dos dicionários, nunca de constante. As palavras são comparadas
    sem acento: "Automacao de contas" também é ativo.
    """
    q = " ".join(nome.strip().lower().split())
    if len(q) < TAMANHO_MINIMO_AVALIADO:
        return ()
    if nome_normalizado(q) in {nome_normalizado(n) for n in nomes_de_ativos}:
        return ()
    if _tem_palavra_de_ativo(q, palavras):
        return ()

    curto = len(q.split()) <= PALAVRAS_DE_NOME_CURTO
    do_catalogo = [
        item.nome
        for item in catalogo
        if (curto and item.produto.lower() in q)
        or q in item.produto.lower()
        or q in item.nome.lower()
    ]
    if do_catalogo:
        return tuple(do_catalogo[:MAXIMO_DE_ACHADOS])

    tem_digito = bool(re.search(r"\d", q))
    for termo in termos:
        if q == termo or q.startswith(f"{termo} ") or (curto and termo in q and tem_digito):
            return (termo,)
    return ()


def _tem_palavra_de_ativo(q: str, palavras: Iterable[str]) -> bool:
    sem_acento = _sem_acento(q)
    return any(
        re.search(rf"\b{re.escape(_sem_acento(p.lower()))}\b", sem_acento) for p in palavras
    )
