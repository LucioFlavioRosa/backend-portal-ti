"""A criticidade Alta ou Crítica eleva a ficha Básica para a Intermediária (§6.2 do refinamento).

Na edição, a regra vale na hora (`editar_paisagem`). Aqui ela é aplicada à base que já existia.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoEvento
from app.banco.tabelas_vocabulario import Profundidade
from app.dominio.profundidade import CRITICIDADES_QUE_ELEVAM, elevada_pela_criticidade


@dataclass(frozen=True)
class AtivoElevado:
    id: UUID
    nome: str
    criticidade: str


def elevar_o_ativo(sessao: Session, a: Ativo, autor_id: UUID | None) -> bool:
    """Na edição da criticidade e ao reclassificar: a Básica de criticidade Alta ou Crítica
    sobe, com registro no histórico. Descontinuado fica como está."""
    nova = elevada_pela_criticidade(a.profundidade, a.criticidade)
    if nova is None or a.situacao == "desativado":
        return False
    a.profundidade = nova
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="profundidade_elevada",
            texto=(
                f"Profundidade elevada para {sessao.get(Profundidade, nova).rotulo} "
                f"pela criticidade {a.criticidade}"
            ),
            por=autor_id,
        )
    )
    return True


def elevar_pela_criticidade(
    sessao: Session, *, simular: bool, autor_id: UUID | None = None
) -> list[AtivoElevado]:
    """Com `simular`, só lista. Descontinuado fica como está: não recebe ficha nova."""
    candidatos = sessao.scalars(
        select(Ativo)
        .where(
            Ativo.profundidade == "basica",
            Ativo.criticidade.in_(CRITICIDADES_QUE_ELEVAM),
            Ativo.situacao != "desativado",
        )
        .order_by(Ativo.nome)
        .with_for_update()
    ).all()
    elevados = [
        AtivoElevado(a.id, a.nome, a.criticidade or "")
        for a in candidatos
        if elevada_pela_criticidade(a.profundidade, a.criticidade)
    ]
    if not simular:
        for a in candidatos:
            elevar_o_ativo(sessao, a, autor_id)
    sessao.flush()
    return elevados
