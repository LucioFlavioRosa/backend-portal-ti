"""Uso medido do ativo (V3). Quem edita a ficha grava a medição dele."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.api.dependencias import UsuarioLogado
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import medir_uso
from app.esquemas.ativos import Ficha
from app.esquemas.uso import UsoEdicao

rotas = APIRouter(prefix="/api/ativos", tags=["uso"])


@rotas.put("/{id}/uso")
def gravar(sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: UsoEdicao) -> Ficha:
    return medir_uso.gravar(sessao, id, dados, usuario)