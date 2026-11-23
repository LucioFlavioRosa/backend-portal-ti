"""Os sistemas com mais conexões, na tela inicial das Interdependências (daily de 19/11)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Dependencia
from app.dominio.inventario import AtivoNaBase
from app.esquemas.ativos import MaisConectadoSaida


def mais_conectados(
    sessao: Session, base: Sequence[AtivoNaBase], limite: int
) -> list[MaisConectadoSaida]:
    """Conta as dependências nas duas pontas, confirmadas e "a confirmar".

    ``base`` já vem com o filtro de torre e status: quem está fora dele não aparece, mas a ligação
    com ele conta para quem está dentro. A ligação de um ativo com ele mesmo conta uma vez.
    """
    sistemas = {a.id: a for a in base if a.tipo == "sistema"}
    total: Counter[UUID] = Counter()
    a_confirmar: Counter[UUID] = Counter()
    ligacoes = sessao.execute(
        select(Dependencia.origem_id, Dependencia.destino_id, Dependencia.a_confirmar)
    )
    for origem, destino, confirmar in ligacoes:
        for ponta in {origem, destino} - {None}:
            if ponta in sistemas:
                total[ponta] += 1
                if confirmar:
                    a_confirmar[ponta] += 1
    ordem = sorted(total, key=lambda i: (-total[i], sistemas[i].nome.casefold()))
    return [
        MaisConectadoSaida(
            id=i,
            nome=sistemas[i].nome,
            conexoes=total[i],
            a_confirmar=a_confirmar[i],
            criticidade=sistemas[i].criticidade,
        )
        for i in ordem[:limite]
    ]
