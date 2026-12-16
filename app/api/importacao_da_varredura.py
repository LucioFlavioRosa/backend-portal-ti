"""Importação da varredura pela tela (U1). Só `importa_varredura` (Plataforma)."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import importar_pela_tela
from app.dominio.arquivo_da_varredura import TAMANHO_MAXIMO
from app.dominio.identidade import UsuarioAtual
from app.esquemas.importacao_da_varredura import ImportacaoResumo, ImportacaoSaida

rotas = APIRouter(prefix="/api/importacoes-da-varredura", tags=["importação da varredura"])

QuemImporta = Annotated[UsuarioAtual, Depends(exigir_bandeira("importa_varredura"))]


def conteudo_enviado(arquivo: UploadFile) -> bytes:
    """Lê o arquivo enviado até um byte além do teto (basta para a regra recusar o excesso)."""
    return arquivo.file.read(TAMANHO_MAXIMO + 1)


def csv_para_baixar(nome: str, conteudo: bytes) -> Response:
    """Entrega o relatório em CSV como anexo (baixar, download), sem o navegador adivinhar."""
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(nome)}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@rotas.post("",status_code=status.HTTP_201_CREATED)
def simular(
    sessao: SessaoDoPedido, usuario: QuemImporta, arquivo: Annotated[UploadFile, File()]
) -> ImportacaoSaida:
    """Sobe o CSV e simula: nada muda nas fichas. O tipo sai do cabeçalho."""
    return importar_pela_tela.simular(sessao, arquivo.filename, conteudo_enviado(arquivo), usuario)


@rotas.post("/{iid}/aplicacao")
def aplicar(
    sessao: SessaoDoPedido,
    usuario: QuemImporta,
    iid: UUID,
    arquivo: Annotated[UploadFile, File()],
) -> ImportacaoSaida:
    """Aplica. O arquivo volta da tela e precisa ser o mesmo que foi simulado."""
    return importar_pela_tela.aplicar(sessao, iid, conteudo_enviado(arquivo), usuario)


@rotas.get("")
def listar(sessao: SessaoDoPedido, _usuario: QuemImporta) -> list[ImportacaoResumo]:
    return importar_pela_tela.listar(sessao)


@rotas.get("/{iid}")
def ler(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID) -> ImportacaoSaida:
    return importar_pela_tela.ler(sessao, iid)


@rotas.get("/{iid}/relatorio", responses={200: {"content": {"text/csv": {}}}})
def relatorio(
    sessao: SessaoDoPedido,
    _usuario: QuemImporta,
    iid: UUID,
    de: Literal["simulacao", "aplicacao"] = "simulacao",
) -> Response:
    return csv_para_baixar(*importar_pela_tela.relatorio(sessao, iid, de))
