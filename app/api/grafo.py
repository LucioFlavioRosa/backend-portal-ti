"""Dependências e simulação de parada. O grafo é aberto a quem lê o inventário."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencias import UsuarioLogado, exigir_bandeira
from app.api.leituras import CacheDoPedido, RecorteDoPedido, base_guardada, conferir_situacao
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import (
    ler_ficha,
    listar_mais_conectadas,
    manter_dependencias,
    simular_parada,
)
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import (
    DependenciasEdicao,
    DependenciasSaida,
    Ficha,
    ImpactoSaida,
    LigacaoSaida,
    MaisConectadoSaida,
)

rotas = APIRouter(prefix="/api", tags=["dependências e impacto"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]


@rotas.get("/ativos/{id}/dependencias")
def ler(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID) -> DependenciasSaida:
    return ler_ficha.ler(sessao, id, usuario).dependencias


@rotas.put("/ativos/{id}/dependencias")
def salvar(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: DependenciasEdicao
) -> Ficha:
    """Sem uso no front depois da FN-2F: a ficha edita por `PUT /api/ativos/{id}/registro` (D13)."""
    return manter_dependencias.salvar(sessao, id, dados, usuario)


@rotas.get("/dependencias")
def todas(sessao: SessaoDoPedido, _usuario: QuemLe) -> list[LigacaoSaida]:
    return simular_parada.todas_as_ligacoes(sessao)


@rotas.get("/dependencias/mais-conectadas")
def mais_conectadas(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    recorte: RecorteDoPedido,
    cache: CacheDoPedido,
    limite: Annotated[int, Query(ge=1, le=50)] = 12,
) -> list[MaisConectadoSaida]:
    """Tela inicial das Interdependências: a permissão de `/impacto` e o filtro de status."""
    conferir_situacao(sessao, recorte.situacao)
    base = recorte.aplicar(base_guardada(sessao, cache))
    return listar_mais_conectadas.mais_conectados(sessao, base, limite)


@rotas.get("/impacto/{id}")
def impacto(sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID) -> ImpactoSaida:
    return simular_parada.simulacao(sessao, id)
