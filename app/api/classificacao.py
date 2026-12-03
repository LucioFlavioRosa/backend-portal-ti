"""A fila de classificação e a reclassificação, que vale na hora."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import classificar_ativo
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import ClassificacaoEntrada, Ficha, PedidoEntrada
from app.esquemas.classificacao import ItemDaFila, PedidoDeReclassificacaoSaida

rotas = APIRouter(prefix="/api", tags=["fila e reclassificação"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemClassifica = Annotated[UsuarioAtual, Depends(exigir_bandeira("classifica_fila"))]
QuemPede = Annotated[UsuarioAtual, Depends(exigir_bandeira("registra_ativo"))]


@rotas.get("/fila-de-classificacao")
def fila(sessao: SessaoDoPedido, _usuario: QuemLe) -> list[ItemDaFila]:
    return classificar_ativo.listar_fila(sessao)


@rotas.post("/ativos/{id}/classificacao")
def concluir(
    sessao: SessaoDoPedido, usuario: QuemClassifica, id: UUID, dados: ClassificacaoEntrada
) -> Ficha:
    return classificar_ativo.concluir(sessao, id, dados, usuario)


@rotas.post("/ativos/{id}/reclassificacoes", status_code=201)
def reclassificar(
    sessao: SessaoDoPedido, usuario: QuemPede, id: UUID, dados: PedidoEntrada
) -> Ficha:
    """Reclassifica o ativo na hora, sem aprovação (mudar natureza, gestão, profundidade).

    Responde 201 com a ficha já reclassificada, como o front em produção espera.
    """
    return classificar_ativo.reclassificar(sessao, id, dados, usuario)


@rotas.get("/reclassificacoes")
def pedidos(
    sessao: SessaoDoPedido,
    usuario: QuemLe,
    situacao: Literal["pendente", "aprovado", "recusado", "arquivado"] | None = None,
) -> list[PedidoDeReclassificacaoSaida]:
    return classificar_ativo.listar_pedidos(sessao, situacao, usuario)
