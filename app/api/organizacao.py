"""Torres, N2, áreas e pessoas: quem lê o inventário vê, quem administra dicionários mantém."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import manter_organizacao
from app.dominio.identidade import UsuarioAtual
from app.esquemas.organizacao import (
    AreaEdicao,
    AreaNova,
    AreaSaida,
    N2Edicao,
    N2Novo,
    N2Saida,
    OrganizacaoSaida,
    PessoaEdicao,
    PessoaNova,
    PessoaSaida,
    TorreEdicao,
    TorreNova,
    TorreSaida,
)

rotas = APIRouter(prefix="/api", tags=["organização"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemMantem = Annotated[UsuarioAtual, Depends(exigir_bandeira("administra_dicionarios"))]


@rotas.get("/organizacao")
def consultar(sessao: SessaoDoPedido, _usuario: QuemLe) -> OrganizacaoSaida:
    return manter_organizacao.consultar(sessao)


@rotas.get("/pessoas")
def buscar_pessoas(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[PessoaSaida]:
    """Até 50 pessoas, pelo nome ou pelo e-mail."""
    return manter_organizacao.buscar_pessoas(sessao, q)


@rotas.post("/organizacao/torres", status_code=status.HTTP_201_CREATED)
def cadastrar_torre(sessao: SessaoDoPedido, usuario: QuemMantem, dados: TorreNova) -> TorreSaida:
    return manter_organizacao.cadastrar_torre(sessao, dados, usuario)


@rotas.put("/organizacao/torres/{id}")
def editar_torre(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: TorreEdicao
) -> TorreSaida:
    return manter_organizacao.editar_torre(sessao, id, dados)


@rotas.post("/organizacao/n2", status_code=status.HTTP_201_CREATED)
def cadastrar_n2(sessao: SessaoDoPedido, usuario: QuemMantem, dados: N2Novo) -> N2Saida:
    return manter_organizacao.cadastrar_n2(sessao, dados, usuario)


@rotas.put("/organizacao/n2/{id}")
def editar_n2(sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: N2Edicao) -> N2Saida:
    return manter_organizacao.editar_n2(sessao, id, dados)


@rotas.post("/organizacao/areas", status_code=status.HTTP_201_CREATED)
def cadastrar_area(sessao: SessaoDoPedido, usuario: QuemMantem, dados: AreaNova) -> AreaSaida:
    return manter_organizacao.cadastrar_area(sessao, dados, usuario)


@rotas.put("/organizacao/areas/{id}")
def editar_area(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, dados: AreaEdicao
) -> AreaSaida:
    return manter_organizacao.editar_area(sessao, id, dados)


@rotas.post("/organizacao/pessoas", status_code=status.HTTP_201_CREATED)
def cadastrar_pessoa(sessao: SessaoDoPedido, usuario: QuemMantem, dados: PessoaNova) -> PessoaSaida:
    return manter_organizacao.cadastrar_pessoa(sessao, dados, usuario)


@rotas.put("/organizacao/pessoas/{id}")
def editar_pessoa(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, dados: PessoaEdicao
) -> PessoaSaida:
    return manter_organizacao.editar_pessoa(sessao, id, dados)
