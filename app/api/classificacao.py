"""A fila de classificação e o pedido de reclassificação."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import classificar_ativo
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import ClassificacaoEntrada, Ficha, PedidoEntrada
from app.esquemas.classificacao import (
    DecisaoEntrada,
    ItemDaFila,
    PedidoDeReclassificacaoSaida,
)

rotas = APIRouter(prefix="/api", tags=["fila e reclassificação"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemClassifica = Annotated[UsuarioAtual, Depends(exigir_bandeira("classifica_fila"))]
QuemPede = Annotated[UsuarioAtual, Depends(exigir_bandeira("registra_ativo"))]
QuemDecide = Annotated[UsuarioAtual, Depends(exigir_bandeira("decide_reclassificacao"))]


@rotas.get("/fila-de-classificacao")
def fila(sessao: SessaoDoPedido, _usuario: QuemLe) -> list[ItemDaFila]:
    return classificar_ativo.listar_fila(sessao)


@rotas.post("/ativos/{id}/classificacao")
def concluir(
    sessao: SessaoDoPedido, usuario: QuemClassifica, id: UUID, dados: ClassificacaoEntrada
) -> Ficha:
    return classificar_ativo.concluir(sessao, id, dados, usuario)


@rotas.post("/ativos/{id}/reclassificacoes", status_code=201)
def pedir(sessao: SessaoDoPedido, usuario: QuemPede, id: UUID, dados: PedidoEntrada) -> Ficha:
    return classificar_ativo.pedir(sessao, id, dados, usuario)


@rotas.get("/reclassificacoes")
def pedidos(
    sessao: SessaoDoPedido,
    usuario: QuemLe,
    situacao: Literal["pendente", "aprovado", "recusado"] | None = None,
) -> list[PedidoDeReclassificacaoSaida]:
    return classificar_ativo.listar_pedidos(sessao, situacao, usuario)


@rotas.post("/reclassificacoes/{pid}/decisao")
def decidir(sessao: SessaoDoPedido, usuario: QuemDecide, pid: UUID, dados: DecisaoEntrada) -> Ficha:
    return classificar_ativo.decidir(sessao, pid, dados, usuario)
