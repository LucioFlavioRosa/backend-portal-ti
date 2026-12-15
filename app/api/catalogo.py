"""O catálogo. A data é de quem mantém o catálogo; radar e exceção, da Arquitetura."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencias import UsuarioLogado, exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import consultar_catalogo, manter_catalogo
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import Ficha
from app.esquemas.catalogo import (
    CadastroDeTecnologia,
    EdicaoDeTecnologia,
    EdicaoDeTecnologiaSaida,
    ExcecaoEntrada,
    LigacaoDeTecnologias,
    PreChecagemEntrada,
    PreChecagemSaida,
    RadarEdicao,
    TecnologiaDetalhe,
    TecnologiaSaida,
)

rotas = APIRouter(prefix="/api", tags=["catálogo de tecnologias"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemCadastra = Annotated[UsuarioAtual, Depends(exigir_bandeira("cadastra_tecnologia"))]
QuemDefineRadar = Annotated[UsuarioAtual, Depends(exigir_bandeira("define_radar"))]


@rotas.get("/tecnologias")
def listar(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    tipo: str | None = None,
    situacao: str | None = None,
    radar: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[TecnologiaSaida]:
    return consultar_catalogo.listar(sessao, tipo=tipo, situacao=situacao, radar=radar, q=q)


@rotas.post("/tecnologias/pre-checagem")
def pre_checar(
    sessao: SessaoDoPedido, _usuario: QuemCadastra, dados: PreChecagemEntrada
) -> PreChecagemSaida:
    return manter_catalogo.pre_checar(sessao, dados.produto, dados.versao)


@rotas.post("/tecnologias", status_code=status.HTTP_201_CREATED)
def cadastrar(
    sessao: SessaoDoPedido, usuario: QuemCadastra, dados: CadastroDeTecnologia
) -> TecnologiaSaida:
    return manter_catalogo.cadastrar(sessao, dados, usuario)


@rotas.get("/tecnologias/{tid}")
def detalhe(sessao: SessaoDoPedido, _usuario: QuemLe, tid: UUID) -> TecnologiaDetalhe:
    return consultar_catalogo.detalhe(sessao, tid)


@rotas.patch("/tecnologias/{tid}")
def editar(
    sessao: SessaoDoPedido, usuario: QuemCadastra, tid: UUID, dados: EdicaoDeTecnologia
) -> EdicaoDeTecnologiaSaida:
    return manter_catalogo.editar(sessao, tid, dados, usuario)


@rotas.delete("/tecnologias/{tid}", status_code=status.HTTP_204_NO_CONTENT)
def excluir(
    sessao: SessaoDoPedido, usuario: QuemCadastra, tid: UUID, versao_registro: int
) -> None:
    """Só a tecnologia que nenhum ativo usa (409). A linha fica, inativa, com o evento."""
    manter_catalogo.excluir(sessao, tid, versao_registro, usuario)


@rotas.put("/tecnologias/{tid}/radar")
def definir_radar(
    sessao: SessaoDoPedido, usuario: QuemDefineRadar, tid: UUID, dados: RadarEdicao
) -> TecnologiaSaida:
    return manter_catalogo.definir_radar(sessao, tid, dados, usuario)


@rotas.put("/ativos/{id}/tecnologias")
def ligar(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: LigacaoDeTecnologias
) -> Ficha:
    """Sem uso no front depois da FN-2F: a ficha edita por `PUT /api/ativos/{id}/registro` (D13)."""
    return manter_catalogo.ligar_ao_ativo(sessao, id, dados, usuario)


@rotas.post("/ativos/{id}/excecoes", status_code=status.HTTP_201_CREATED)
def aceitar_excecao(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: ExcecaoEntrada
) -> Ficha:
    return manter_catalogo.aceitar_excecao(sessao, id, dados, usuario)


@rotas.delete("/ativos/{id}/excecoes/{eid}")
def revogar_excecao(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, eid: UUID
) -> Ficha:
    return manter_catalogo.revogar_excecao(sessao, id, eid, usuario)
