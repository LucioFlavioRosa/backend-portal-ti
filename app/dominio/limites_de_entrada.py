"""Os tamanhos máximos da entrada do ativo e do acesso (P78 das pendências, provisório).

O limite vale só para o valor novo: o que já está gravado continua editável nos outros
campos.
"""

from __future__ import annotations

from app.dominio.erros import RegraViolada

DESCRICAO_MAXIMA = 4000
CMDB_MAXIMO = 200
TORRES_DE_ACESSO_MAXIMO = 50


def exigir_ate(texto: str | None, maximo: int, rotulo: str) -> None:
    """Recusa o texto acima do tamanho máximo (limite, comprimento, caracteres demais).

    Args:
        texto: o valor enviado; nulo passa.
        maximo: quantos caracteres cabem.
        rotulo: o nome do campo na frase, com maiúscula ("O que ele faz").
    Raises:
        RegraViolada: o texto passou do máximo.
    """
    if texto is not None and len(texto) > maximo:
        raise RegraViolada(f"{rotulo} pode ter até {maximo} caracteres.")


def exigir_torres_de_acesso(torres: tuple[str, ...]) -> None:
    """Recusa concessão de acesso com torres demais (escopo, alcance, lista de torres).

    Raises:
        RegraViolada: mais torres do que o máximo.
    """
    if len(torres) > TORRES_DE_ACESSO_MAXIMO:
        raise RegraViolada(f"Escolha até {TORRES_DE_ACESSO_MAXIMO} torres.")
