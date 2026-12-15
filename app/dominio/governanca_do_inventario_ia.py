"""Inventário de Agentes de IA: regras da governança dos itens (responsável, revisão, desativação).

Cada ação vira um evento no histórico do item (`ia_agente_evento`), com o texto daqui.
"""

from __future__ import annotations

#: Tipo do evento -> texto do histórico; `{email}` é o responsável atribuído.
_TEXTOS = {
    "responsavel_definido": "Responsável definido: {email}.",
    "revisao_solicitada": "Revisão solicitada ao responsável.",
    "desativacao_marcada": "Marcado para desativação.",
    "desativacao_desfeita": "Marcação para desativação desfeita.",
}


def descricao_do_evento(
    tipo: str, *, email: str | None = None, observacao: str | None = None
) -> str:
    """Escreve o texto do evento no histórico do item (histórico, evento, auditoria, trilha).

    Args:
        tipo: um dos quatro tipos de `ia_agente_evento`.
        email: o responsável, só em `responsavel_definido`.
        observacao: o que quem agiu escreveu; entra no fim, se houver.
    """
    texto = _TEXTOS[tipo].format(email=email)
    return f"{texto} Observação: {observacao}" if observacao else texto


def evento_da_desativacao(marcado_antes: bool, marcado: bool) -> str | None:
    """Decide o evento ao marcar ou desfazer a desativação (desativação, marcação, desfazer).

    Returns:
        `desativacao_marcada` ou `desativacao_desfeita`; nulo quando o valor não muda, e aí
        nada se grava.
    """
    if marcado_antes == marcado:
        return None
    return "desativacao_marcada" if marcado else "desativacao_desfeita"
