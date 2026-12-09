"""Inventário de Agentes de IA (IA-3): importações da página Arquivos. Só `importa_agentes_ia`.

Não há rota que baixe o original (IA-D15): o export do inventário traz as instruções dos
agentes, que nunca saem pela API (IA-D3).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.api.dependencias import exigir_bandeira
from app.api.parametros import Pagina
from app.armazenamento import blob
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import importar_inventario_ia as importar
from app.configuracao import obter_configuracao
from app.dominio.identidade import UsuarioAtual
from app.esquemas.inventario_ia import (
    Estado,
    ImportacaoSaida,
    PaginaDeImportacoes,
    TipoDeArquivo,
    TipoDeArquivoSaida,
)

rotas = APIRouter(prefix="/api/inventario-ia", tags=["inventário de agentes de IA"])

QuemImporta = Annotated[UsuarioAtual, Depends(exigir_bandeira("importa_agentes_ia"))]


def _sem_armazenamento(erro: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(erro))


@rotas.get("/importacoes/tipos")
def listar_tipos(sessao: SessaoDoPedido, _usuario: QuemImporta) -> list[TipoDeArquivoSaida]:
    """Lista os nove tipos de arquivo com situação e ativa (fontes, exports, página Arquivos)."""
    return importar.tipos(sessao)


@rotas.post("/importacoes", status_code=status.HTTP_201_CREATED)
def enviar(
    sessao: SessaoDoPedido,
    usuario: QuemImporta,
    arquivo: Annotated[UploadFile, File()],
    data_referencia: Annotated[date | None, Form()] = None,
    tipo_arquivo: Annotated[TipoDeArquivo | None, Form()] = None,
) -> ImportacaoSaida:
    """Envia um export e importa na própria requisição (envio, importação, arquivo, relatório)."""
    # Um byte além do teto basta para a regra recusar sem ler um arquivo gigante.
    conteudo = arquivo.file.read(obter_configuracao().inventario_ia_tamanho_maximo + 1)
    enviado = importar.ArquivoEnviado(arquivo.filename, conteudo, data_referencia, tipo_arquivo)
    try:
        return importar.enviar(sessao, enviado, usuario)
    except blob.ArmazenamentoDesligado as erro:
        raise _sem_armazenamento(erro) from erro


@rotas.get("/importacoes")
def listar(
    sessao: SessaoDoPedido,
    _usuario: QuemImporta,
    tipo_arquivo: TipoDeArquivo | None = None,
    status_da_importacao: Annotated[Estado | None, Query(alias="status")] = None,
    pagina: Pagina = 1,
    tamanho: Annotated[int, Query(ge=1, le=100)] = 10,
) -> PaginaDeImportacoes:
    """Lista o histórico de importações por tipo e estado (histórico, envios, importações antigas)."""
    return importar.listar(
        sessao, tipo=tipo_arquivo, estado=status_da_importacao, pagina=pagina, tamanho=tamanho
    )


@rotas.get("/importacoes/{iid}")
def ler(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID) -> ImportacaoSaida:
    """Lê uma importação: estado, contagens, avisos e erros (ficha, detalhe, resultado do envio)."""
    return importar.ler(sessao, iid)


def _rota_da_acao(acao: Callable[..., ImportacaoSaida]) -> Callable[..., ImportacaoSaida]:
    """Monta a rota de uma ação sobre uma importação (confirmar, cancelar, reativar)."""

    def rota(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID) -> ImportacaoSaida:
        try:
            return acao(sessao, iid)
        except blob.ArmazenamentoDesligado as erro:
            raise _sem_armazenamento(erro) from erro

    return rota


#: Caminho -> a ação e o que ela faz. Todas respondem a importação depois da ação.
_ACOES = {
    "confirmacao": (importar.confirmar, "Segue com uma importação que aguarda confirmação."),
    "cancelamento": (importar.cancelar, "Cancela uma importação que aguarda confirmação."),
    "ativacao": (importar.reativar, "Reativa uma importação concluída como a ativa do tipo."),
}
for _caminho, (_acao, _resumo) in _ACOES.items():
    rotas.add_api_route(
        f"/importacoes/{{iid}}/{_caminho}",
        _rota_da_acao(_acao),
        methods=["POST"],
        name=_caminho,
        summary=_resumo,
        response_model=ImportacaoSaida,
    )
