"""Detalhes da varredura (D1): só leitura, para quem lê a ficha. Os dados entram pelo comando."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.api.dependencias import exigir_bandeira
from app.api.parametros import Pagina
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import consultar_detalhes_da_varredura as detalhes
from app.dominio.identidade import UsuarioAtual
from app.esquemas.detalhes_da_varredura import PaginaDeObjetos, ResumoDosDetalhes

rotas = APIRouter(prefix="/api/ativos", tags=["detalhes da varredura"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
Fonte = Annotated[str, Query()]
Texto = Annotated[str | None, Query(max_length=200)]
#: Pode repetir: `ambiente=prd&ambiente=qas`, `objeto=tabela&objeto=view`, `sentido=leitura`.
Ambientes = Annotated[list[str] | None, Query()]
Sentidos = Annotated[list[str] | None, Query()]


@rotas.get("/{id}/detalhes-da-varredura")
def resumo(
    sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID, fonte: Fonte = "databricks"
) -> ResumoDosDetalhes:
    return detalhes.resumo(sessao, id, fonte)


def _filtro(  # noqa: PLR0913
    fonte: Fonte = "databricks",
    ligacao: Texto = None,
    objeto: Ambientes = None,
    schema: Texto = None,
    ambiente: Ambientes = None,
    q: Texto = None,
    ordem: str = "nome",
    sentido: Sentidos = None,
) -> detalhes.FiltroDosObjetos:
    return detalhes.FiltroDosObjetos(fonte, ligacao, objeto, schema, ambiente, q, ordem, sentido)


#: Os mesmos filtros (parâmetros da URL) na lista e no CSV.
Filtro = Annotated[detalhes.FiltroDosObjetos, Depends(_filtro)]


@rotas.get("/{id}/detalhes-da-varredura/objetos")
def objetos(
    sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID, filtro: Filtro, pagina: Pagina = 1
) -> PaginaDeObjetos:
    return detalhes.objetos(sessao, id, filtro, pagina)


@rotas.get("/{id}/detalhes-da-varredura/objetos.csv")
def objetos_em_csv(sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID, filtro: Filtro) -> Response:
    conteudo = detalhes.objetos_em_csv(sessao, id, filtro)
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="detalhes-{filtro.fonte}.csv"'},
    )
