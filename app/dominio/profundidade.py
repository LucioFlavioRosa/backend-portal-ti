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
    if sim >= 3:
        return "profunda"
    # Processo crítico (pergunta 1) é no mínimo Intermediária (refinamento de campos, §6.2).
    if sim == 2 or respostas[0] == "sim":
        return "intermediaria"
    return "basica"


#: A criticidade que pede ao menos a Intermediária (refinamento de campos, §6.2).
CRITICIDADES_QUE_ELEVAM = frozenset({"Alta", "Crítica"})


def elevada_pela_criticidade(profundidade: str | None, criticidade: str | None) -> str | None:
    """A profundidade nova, ou `None` se não muda. Só sobe, e só da Básica: descer é por
    reclassificação."""
    if profundidade == "basica" and criticidade in CRITICIDADES_QUE_ELEVAM:
        return "intermediaria"
    return None
