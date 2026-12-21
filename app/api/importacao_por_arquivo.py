"""As rotas que as importações por arquivo têm em comum: simular, aplicar, histórico e relatório."""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType
from typing import Annotated, Literal, NamedTuple
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.dominio.arquivo_da_varredura import TAMANHO_MAXIMO
from app.dominio.identidade import UsuarioAtual

#: Só o superusuário importa: a bandeira da importação da varredura vale para a planilha.
QuemImporta = Annotated[UsuarioAtual, Depends(exigir_bandeira("importa_varredura"))]


class Envio(NamedTuple):
    """O arquivo que subiu pela tela: o nome que o navegador mandou e o conteúdo."""

    nome: str | None
    conteudo: bytes


def arquivo_enviado(arquivo: Annotated[UploadFile, File()]) -> Envio:
    """Lê o arquivo enviado até um byte além do teto (basta para a regra recusar o excesso)."""
    return Envio(arquivo.filename, arquivo.file.read(TAMANHO_MAXIMO + 1))


Enviado = Annotated[Envio, Depends(arquivo_enviado)]
#: Qual relatório baixar: o da simulação ou o da aplicação.
RelatorioDe = Literal["simulacao", "aplicacao"]
_RESPOSTA_CSV = {200: {"content": {"text/csv": {}}}}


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


def rotas_da_importacao(
    rotas: APIRouter,
    casos: ModuleType,
    *,
    saida: type[BaseModel],
    resumo: type[BaseModel],
    simulacao: str,
    historico: str,
    antes_de_listar: Callable[[Session], object] | None = None,
) -> None:
    """Põe no roteador as rotas de simular, aplicar, listar o histórico e baixar o relatório.

    Args:
        casos: o módulo de casos de uso, com `simular`, `aplicar`, `listar` e `relatorio`.
        saida: o que simular e aplicar devolvem.
        resumo: uma linha do histórico.
        simulacao, historico: os caminhos (a varredura usa a raiz; a planilha, caminhos próprios).
        antes_de_listar: roda antes do histórico (a varredura fecha o que venceu da bruta).
    """

    @rotas.post(simulacao, status_code=status.HTTP_201_CREATED, response_model=saida)
    def simular(sessao: SessaoDoPedido, usuario: QuemImporta, envio: Enviado):  # noqa: ANN202
        """Sobe o arquivo e simula: nada muda nas fichas."""
        return casos.simular(sessao, *envio, usuario)

    @rotas.post("/{iid}/aplicacao", response_model=saida)
    def aplicar(sessao: SessaoDoPedido, usuario: QuemImporta, iid: UUID, envio: Enviado):  # noqa: ANN202
        """Aplica. O arquivo volta da tela e precisa ser o mesmo que foi simulado."""
        return casos.aplicar(sessao, iid, envio.conteudo, usuario)

    @rotas.get(historico, response_model=list[resumo])
    def listar(sessao: SessaoDoPedido, _usuario: QuemImporta):  # noqa: ANN202
        """O histórico, da importação mais nova à mais velha, até 50."""
        if antes_de_listar is not None:
            antes_de_listar(sessao)
        return casos.listar(sessao)

    @rotas.get("/{iid}/relatorio", responses=_RESPOSTA_CSV)
    def relatorio(
        sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID, de: RelatorioDe = "simulacao"
    ) -> Response:
        """O relatório da simulação ou da aplicação em CSV, com o motivo de cada linha."""
        return csv_para_baixar(*casos.relatorio(sessao, iid, de))
