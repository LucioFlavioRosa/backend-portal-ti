"""Identificadores técnicos (varreduras na plataforma, V1). Só `mantem_identificadores`, sem
recorte de torre."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencias import QuemEOwner, UsuarioLogado, exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import consultar_identificadores, manter_identificadores
from app.dominio.identidade import UsuarioAtual
from app.esquemas.identificadores import (
    IdentificadorCriado,
    IdentificadorEntrada,
    IdentificadorSaida,
    LinhaDoMapaDeIdentificadores,
    TipoDeIdentificadorSaida,
)

rotas = APIRouter(prefix="/api", tags=["identificadores técnicos"])

#: O mapa de todos os identificadores é global: só o superusuário.
QuemMantem = Annotated[UsuarioAtual, Depends(exigir_bandeira("mantem_identificadores"))]


@rotas.get("/identificadores/tipos")
def tipos(sessao: SessaoDoPedido, _usuario: QuemEOwner) -> list[TipoDeIdentificadorSaida]:
    """Lista os tipos de identificador técnico (hostname, IP, código) para escolher no ativo.

    Para quem pode ter identificadores a editar: superusuário ou owner de algum ativo.
    """
    return consultar_identificadores.tipos(sessao)


@rotas.get("/ativos/{id}/identificadores")
def listar(sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID) -> list[IdentificadorSaida]:
    return manter_identificadores.listar(sessao, id, usuario)


@rotas.post("/ativos/{id}/identificadores", status_code=status.HTTP_201_CREATED)
def adicionar(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: IdentificadorEntrada
) -> IdentificadorCriado:
    return manter_identificadores.adicionar(sessao, id, dados, usuario)


@rotas.delete("/ativos/{id}/identificadores/{iid}", status_code=status.HTTP_204_NO_CONTENT)
def remover(sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, iid: UUID) -> None:
    manter_identificadores.remover(sessao, id, iid, usuario)


@rotas.get(
    "/identificadores",
    response_model=list[LinhaDoMapaDeIdentificadores],
    responses={200: {"content": {"text/csv": {}}}},
)
def mapa(
    sessao: SessaoDoPedido,
    _usuario: QuemMantem,
    tipo: str | None = None,
    formato: Literal["json", "csv"] = "json",
) -> list[LinhaDoMapaDeIdentificadores] | Response:
    """O mapa que alimenta a próxima conciliação. Com `formato=csv`, `;` em UTF-8 com BOM."""
    linhas = consultar_identificadores.mapa(sessao, tipo)
    if formato == "csv":
        return Response(
            content=consultar_identificadores.mapa_em_csv(linhas),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="identificadores.csv"'},
        )
    return linhas
