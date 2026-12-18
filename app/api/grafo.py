"""Dependências e simulação de parada. O grafo é aberto a quem lê o inventário.

A exceção é a lista dos sistemas fora do inventário, que só o superusuário vê (CA-422).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencias import UsuarioLogado, exigir_bandeira
from app.api.leituras import CacheDoPedido, RecorteDoPedido, base_guardada, conferir_situacao
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import (
    administrar_acessos,
    juntar_nomes_fora_do_inventario,
    ler_ficha,
    listar_fora_do_inventario,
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
from app.esquemas.fora_do_inventario import (
    JuncaoEntrada,
    JuncaoSaida,
    SistemaForaDoInventarioSaida,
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
    """Sem uso no front: a ficha edita por `PUT /api/ativos/{id}/registro`."""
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


@rotas.get("/dependencias/nao-cadastradas")
def fora_do_inventario(
    sessao: SessaoDoPedido, usuario: UsuarioLogado
) -> list[SistemaForaDoInventarioSaida]:
    """Lista os sistemas fora do inventário citados nas ligações (sem cadastro, externos, citados).

    Só o superusuário, conferido no corpo como nas rotas de `/api/acessos`.
    """
    administrar_acessos.exigir_administrador(usuario)
    return listar_fora_do_inventario.listar(sessao)


@rotas.post("/dependencias/nao-cadastradas/juncoes", status_code=status.HTTP_201_CREATED)
def juntar_nomes(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, dados: JuncaoEntrada
) -> JuncaoSaida:
    """Junta um nome fora do inventário a um principal (mesmo sistema, agrupar, unir)."""
    administrar_acessos.exigir_administrador(usuario)
    return juntar_nomes_fora_do_inventario.juntar(sessao, dados, usuario)


@rotas.delete(
    "/dependencias/nao-cadastradas/juncoes/{id}", status_code=status.HTTP_204_NO_CONTENT
)
def separar_nomes(sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID) -> None:
    """Desfaz a junção de nomes, guardando quem e quando (separar, desagrupar, desfazer)."""
    administrar_acessos.exigir_administrador(usuario)
    juntar_nomes_fora_do_inventario.separar(sessao, id, usuario)


@rotas.get("/impacto/{id}")
def impacto(sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID) -> ImpactoSaida:
    return simular_parada.simulacao(sessao, id)
