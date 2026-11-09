"""Busca de nome por palavras: todas precisam aparecer, em qualquer ordem."""

from __future__ import annotations

from app.dominio.nome_do_ativo import nome_normalizado

#: Mais que isso é texto colado, não busca.
MAXIMO_DE_PALAVRAS = 8


def palavras(q: str | None) -> list[str]:
    """Sem acento e minúsculas, como o banco compara. "Pessoa Grupo 1" → pessoa, grupo, 1."""
    return nome_normalizado(q).split()[:MAXIMO_DE_PALAVRAS]
