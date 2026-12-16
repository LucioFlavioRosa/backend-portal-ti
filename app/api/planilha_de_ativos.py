"""A planilha de ativos: baixar o inventário em .xlsx, simular e aplicar o que se edita nela."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.dependencias import exigir_bandeira
from app.api.importacao_por_arquivo import rotas_da_importacao
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import exportar_planilha_de_ativos, importar_planilha_de_ativos
from app.dominio.identidade import UsuarioAtual
from app.dominio.relogio import RelogioDoSistema
from app.esquemas.planilha_de_ativos import ImportacaoDaPlanilhaResumo, ImportacaoDaPlanilhaSaida

#: Antes de `ativos.rotas`: `/ativos/planilha` não pode cair em `/ativos/{id}`.
rotas = APIRouter(prefix="/api/ativos/planilha", tags=["planilha de ativos"])

TIPO_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]


def _anexo(conteudo: bytes, nome: str, tipo: str) -> Response:
    return Response(
        content=conteudo,
        media_type=tipo,
        headers={
            "Content-Disposition": f'attachment; filename="{nome}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@rotas.get("", responses={200: {"content": {TIPO_XLSX: {}}}})
def baixar(sessao: SessaoDoPedido, usuario: QuemLe) -> Response:
    """Baixa o inventário em .xlsx (abas Ativos, Listas e Como preencher).

    As colunas das perguntas restritas só vêm para o papel que as lê na ficha.
    """
    nome = f"ativos-{RelogioDoSistema().hoje().isoformat()}.xlsx"
    return _anexo(exportar_planilha_de_ativos.exportar(sessao, usuario), nome, TIPO_XLSX)


rotas_da_importacao(
    rotas,
    importar_planilha_de_ativos,
    saida=ImportacaoDaPlanilhaSaida,
    resumo=ImportacaoDaPlanilhaResumo,
    simulacao="/simulacao",
    historico="/importacoes",
)
