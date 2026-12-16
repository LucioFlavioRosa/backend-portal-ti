"""Mapa de funções: quem lê o inventário vê, quem administra dicionários edita."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import manter_mapa_de_funcoes as caso
from app.dominio.identidade import UsuarioAtual
from app.esquemas.mapa_de_funcoes import (
    AtivoNaSubdivisao,
    DivisaoEdicao,
    DivisaoNova,
    DivisaoSaida,
    MapaDeFuncoesSaida,
    SubdivisaoEdicao,
    SubdivisaoNova,
    SubdivisaoSaida,
    Transferencia,
)
from app.esquemas.organizacao import Movimento

rotas = APIRouter(prefix="/api/funcoes", tags=["mapa de funções"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemMantem = Annotated[UsuarioAtual, Depends(exigir_bandeira("administra_dicionarios"))]


@rotas.get("/mapa")
def consultar(sessao: SessaoDoPedido, _usuario: QuemLe) -> MapaDeFuncoesSaida:
    """Lista as divisões com as subdivisões e a contagem de ativos (mapa, catálogo)."""
    return caso.consultar(sessao)


@rotas.post("/divisoes", status_code=status.HTTP_201_CREATED)
def cadastrar_divisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, dados: DivisaoNova
) -> DivisaoSaida:
    """Cadastra a divisão no fim do mapa (nova divisão, bloco); nome repetido é 409."""
    return caso.cadastrar_divisao(sessao, dados)


@rotas.put("/divisoes/{id}")
def editar_divisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: DivisaoEdicao
) -> DivisaoSaida:
    """Renomeia a divisão (editar, corrigir); versão velha ou nome repetido é 409."""
    return caso.editar_divisao(sessao, id, dados)


@rotas.post("/divisoes/{id}/mover")
def mover_divisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, movimento: Movimento
) -> MapaDeFuncoesSaida:
    """Troca a divisão de lugar com a vizinha (ordenar, reordenar, posição)."""
    return caso.mover_divisao(sessao, id, movimento)


@rotas.delete("/divisoes/{id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_divisao(sessao: SessaoDoPedido, _usuario: QuemMantem, id: str) -> Response:
    """Exclui a divisão vazia (apagar, remover); com subdivisões é 409 com a contagem."""
    caso.remover_divisao(sessao, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@rotas.post("/subdivisoes", status_code=status.HTTP_201_CREATED)
def cadastrar_subdivisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, dados: SubdivisaoNova
) -> SubdivisaoSaida:
    """Cadastra a subdivisão no fim da divisão (função nova, caixa); nome repetido é 409."""
    return caso.cadastrar_subdivisao(sessao, dados)


@rotas.put("/subdivisoes/{id}")
def editar_subdivisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: SubdivisaoEdicao
) -> SubdivisaoSaida:
    """Renomeia a subdivisão ou a muda de divisão com os ativos (editar, mover de divisão)."""
    return caso.editar_subdivisao(sessao, id, dados)


@rotas.post("/subdivisoes/{id}/mover")
def mover_subdivisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, movimento: Movimento
) -> MapaDeFuncoesSaida:
    """Troca a subdivisão de lugar com a vizinha na divisão (ordenar, reordenar)."""
    return caso.mover_subdivisao(sessao, id, movimento)


@rotas.delete("/subdivisoes/{id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_subdivisao(sessao: SessaoDoPedido, _usuario: QuemMantem, id: str) -> Response:
    """Exclui a subdivisão sem ativos (apagar, remover); com ativos é 409 com a contagem."""
    caso.remover_subdivisao(sessao, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@rotas.get("/subdivisoes/{id}/ativos")
def listar_ativos_da_subdivisao(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str
) -> list[AtivoNaSubdivisao]:
    """Lista os ativos ligados à subdivisão, por nome (transferir, excluir, ligações)."""
    return caso.ativos_da_subdivisao(sessao, id)


@rotas.post("/subdivisoes/{id}/transferencias")
def transferir_ativo(
    sessao: SessaoDoPedido, usuario: QuemMantem, id: str, dados: Transferencia
) -> list[AtivoNaSubdivisao]:
    """Passa um ativo desta subdivisão para outra, nas duas ligações (transferir, trocar).

    Returns:
        Os ativos que ainda restam nesta subdivisão.
    """
    return caso.transferir_ativo(sessao, id, dados, usuario)
