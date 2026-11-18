"""Sugestões da varredura na ficha (V2): confirmar e descartar. Quem edita o ativo decide."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.api.dependencias import UsuarioLogado
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import confirmar_varredura
from app.esquemas.ativos import Ficha
from app.esquemas.varredura import ConfirmacaoEntrada, DescarteEntrada

rotas = APIRouter(prefix="/api/ativos", tags=["varredura"])


@rotas.post("/{id}/varredura/confirmacao")
def confirmar(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: ConfirmacaoEntrada
) -> Ficha:
    return confirmar_varredura.confirmar(
        sessao, id, dados.versao, dados.itens, usuario, todos=dados.todos
    )


@rotas.post("/{id}/varredura/descarte")
def descartar(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: DescarteEntrada
) -> Ficha:
    return confirmar_varredura.descartar(sessao, id, dados.versao, dados.itens, usuario)
