"""A profundidade conta os "sim" das quatro perguntas de triagem (§4 das regras)."""

from __future__ import annotations

from collections.abc import Sequence

from app.dominio.erros import RegraViolada

RESPOSTAS_DA_TRIAGEM = frozenset({"sim", "nao", "nao_sei"})
QUANTAS_PERGUNTAS = 4


def contar_sim(respostas: Sequence[str]) -> int:
    """Decisão P1 de `PENDENCIAS.md`: "não sei" conta como "não". Muda só aqui."""
    return sum(1 for r in respostas if r == "sim")


def profundidade_da_triagem(respostas: Sequence[str]) -> str:
    if len(respostas) != QUANTAS_PERGUNTAS or not RESPOSTAS_DA_TRIAGEM.issuperset(respostas):
        raise RegraViolada("Responda as quatro perguntas.")
    sim = contar_sim(respostas)
    if sim <= 1:
        return "basica"
    return "intermediaria" if sim == 2 else "profunda"
