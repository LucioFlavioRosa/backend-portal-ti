"""Dicionários e perguntas, para quem lê o inventário."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import consultar_vocabulario
from app.dominio.identidade import UsuarioAtual
from app.esquemas.vocabulario import DicionariosSaida, PerguntaSaida

rotas = APIRouter(prefix="/api", tags=["vocabulário"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]


@rotas.get("/dicionarios")
def dicionarios(sessao: SessaoDoPedido, _usuario: QuemLe) -> DicionariosSaida:
    return consultar_vocabulario.dicionarios(sessao)


@rotas.get("/perguntas")
def perguntas(sessao: SessaoDoPedido, _usuario: QuemLe) -> list[PerguntaSaida]:
    return consultar_vocabulario.perguntas(sessao)
