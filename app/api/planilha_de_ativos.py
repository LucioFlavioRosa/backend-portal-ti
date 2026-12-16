"""A planilha de ativos: baixar o inventário em .xlsx, simular e aplicar o que se edita nela."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import exportar_planilha_de_ativos, importar_planilha_de_ativos
from app.dominio.arquivo_da_varredura import TAMANHO_MAXIMO
from app.dominio.identidade import UsuarioAtual
from app.dominio.relogio import RelogioDoSistema
from app.esquemas.planilha_de_ativos import ImportacaoDaPlanilhaResumo, ImportacaoDaPlanilhaSaida

#: Antes de `ativos.rotas`: `/ativos/planilha` não pode cair em `/ativos/{id}`.
rotas = APIRouter(prefix="/api/ativos/planilha", tags=["planilha de ativos"])

TIPO_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
#: A mesma bandeira da importação da varredura: só o superusuário a tem.
QuemImporta = Annotated[UsuarioAtual, Depends(exigir_bandeira("importa_varredura"))]


def _conteudo(arquivo: UploadFile) -> bytes:
    # Lê um byte além do teto: basta para a regra recusar sem carregar um arquivo gigante.
    return arquivo.file.read(TAMANHO_MAXIMO + 1)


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
def baixar(sessao: SessaoDoPedido, _usuario: QuemLe) -> Response:
    """Baixa o inventário em .xlsx (abas Ativos, Listas e Como preencher)."""
    nome = f"ativos-{RelogioDoSistema().hoje().isoformat()}.xlsx"
    return _anexo(exportar_planilha_de_ativos.exportar(sessao), nome, TIPO_XLSX)


@rotas.post("/simulacao", status_code=status.HTTP_201_CREATED)
def simular(
    sessao: SessaoDoPedido, usuario: QuemImporta, arquivo: Annotated[UploadFile, File()]
) -> ImportacaoDaPlanilhaSaida:
    """Sobe a planilha e simula: nada muda nas fichas. Cada linha diz o que faria."""
    return importar_planilha_de_ativos.simular(
        sessao, arquivo.filename, _conteudo(arquivo), usuario
    )


@rotas.post("/{iid}/aplicacao")
def aplicar(
    sessao: SessaoDoPedido,
    usuario: QuemImporta,
    iid: UUID,
    arquivo: Annotated[UploadFile, File()],
) -> ImportacaoDaPlanilhaSaida:
    """Aplica. O arquivo volta da tela e precisa ser o mesmo que foi simulado."""
    return importar_planilha_de_ativos.aplicar(sessao, iid, _conteudo(arquivo), usuario)


@rotas.get("/importacoes")
def listar(sessao: SessaoDoPedido, _usuario: QuemImporta) -> list[ImportacaoDaPlanilhaResumo]:
    """O histórico das planilhas importadas, da mais nova à mais velha, até 50."""
    return importar_planilha_de_ativos.listar(sessao)


@rotas.get("/{iid}/relatorio", responses={200: {"content": {"text/csv": {}}}})
def relatorio(
    sessao: SessaoDoPedido,
    _usuario: QuemImporta,
    iid: UUID,
    de: Literal["simulacao", "aplicacao"] = "simulacao",
) -> Response:
    """O relatório da simulação ou da aplicação em CSV, com o motivo de cada linha recusada."""
    nome, conteudo = importar_planilha_de_ativos.relatorio(sessao, iid, de)
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(nome)}",
            "X-Content-Type-Options": "nosniff",
        },
    )
