"""Dicionários e perguntas, para quem lê o inventário."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import consultar_vocabulario
from app.dominio.identidade import UsuarioAtual
from app.esquemas.vocabulario import DicionariosSaida, FuncaoParaEscolher, PerguntaSaida

rotas = APIRouter(prefix="/api", tags=["vocabulário"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]


@rotas.get("/dicionarios")
def dicionarios(sessao: SessaoDoPedido, _usuario: QuemLe) -> DicionariosSaida:
    return consultar_vocabulario.dicionarios(sessao)


@rotas.get("/funcoes")
def funcoes(sessao: SessaoDoPedido, _usuario: QuemLe) -> list[FuncaoParaEscolher]:
    return consultar_vocabulario.funcoes(sessao)


@rotas.get("/perguntas")
def perguntas(sessao: SessaoDoPedido, usuario: QuemLe) -> list[PerguntaSaida]:
    return consultar_vocabulario.perguntas(sessao, usuario.papel.codigo if usuario.papel else None)
