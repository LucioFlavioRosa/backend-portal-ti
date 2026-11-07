"""Divergências e selo de um ativo. Quem pode editar corrige; o selo é do aprovador."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.dependencias import UsuarioLogado, exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import ler_ficha, manter_qualidade
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import Ficha
from app.esquemas.qualidade import (
    CorrecaoEntrada,
    DivergenciaSaida,
    ResolucaoEntrada,
    SeloSaida,
)

rotas = APIRouter(prefix="/api/ativos", tags=["divergências e selo"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemResolve = Annotated[UsuarioAtual, Depends(exigir_bandeira("resolve_divergencia"))]


@rotas.get("/{id}/divergencias")
def divergencias(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID) -> list[DivergenciaSaida]:
    return ler_ficha.ler(sessao, id, usuario).divergencias


@rotas.post("/{id}/divergencias/{did}/resolucao")
def resolver(
    sessao: SessaoDoPedido, usuario: QuemResolve, id: UUID, did: str, dados: ResolucaoEntrada
) -> Ficha:
    return manter_qualidade.resolver(sessao, id, did, dados, usuario)


@rotas.post("/{id}/divergencias/{did}/correcao")
def corrigir(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, did: str, dados: CorrecaoEntrada
) -> Ficha:
    return manter_qualidade.corrigir(sessao, id, did, dados, usuario)


@rotas.get("/{id}/selo")
def selo(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID) -> SeloSaida:
    return ler_ficha.ler(sessao, id, usuario).selo


@rotas.post("/{id}/selo")
def aprovar(sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID) -> Ficha:
    return manter_qualidade.aprovar_selo(sessao, id, usuario)
