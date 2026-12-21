"""Importação bruta da varredura: criar, enviar as partes, consultar e aplicar.

Só `importa_varredura`. A parte chega como `application/octet-stream`, sem multipart; o teto
do corpo dela é o de `protecao_http.TETO_DA_PARTE`, e a sessão é conferida antes de ler o corpo
(`sessao_antes_do_corpo`).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request, status

from app.api.importacao_por_arquivo import QuemImporta
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import importar_varredura_bruta as casos
from app.dominio import arquivo_bruto as regra
from app.esquemas.importacao_bruta import ImportacaoBrutaEntrada, ImportacaoBrutaSaida, ParteSaida

rotas = APIRouter(
    prefix="/api/importacoes-da-varredura/brutas", tags=["importação da varredura"]
)

_MIB = regra.PARTE // (1024 * 1024)
PARTE_GRANDE = f"A parte passa de {_MIB} MiB. Corte o arquivo em partes de {_MIB} MiB."
OCTET_STREAM = "application/octet-stream"
SO_OCTET_STREAM = f"Envie a parte como {OCTET_STREAM}, só os bytes, sem multipart."
#: O corpo da parte no OpenAPI: bytes, e não JSON (a rota o lê em fluxo).
_CORPO_BINARIO = {
    "requestBody": {
        "required": True,
        "content": {OCTET_STREAM: {"schema": {"type": "string", "format": "binary"}}},
    }
}


async def corpo_da_parte(requisicao: Request) -> bytes:
    """Lê o corpo da parte até 8 MiB e recusa o que passar (parte, octet-stream, 413).

    Raises:
        HTTPException: 415 sem `application/octet-stream`; 413 acima de 8 MiB.
    """
    tipo = requisicao.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if tipo != OCTET_STREAM:
        raise HTTPException(415, SO_OCTET_STREAM)
    corpo = bytearray()
    async for pedaco in requisicao.stream():
        corpo += pedaco
        if len(corpo) > regra.PARTE:
            raise HTTPException(413, PARTE_GRANDE)
    return bytes(corpo)


Corpo = Annotated[bytes, Depends(corpo_da_parte)]


@rotas.post("", status_code=status.HTTP_201_CREATED, response_model=ImportacaoBrutaSaida)
def criar(sessao: SessaoDoPedido, usuario: QuemImporta, entrada: ImportacaoBrutaEntrada):  # noqa: ANN201
    """Cria a importação e diz de cada arquivo se é enviado (usado, não usado, repetido)."""
    return casos.criar(sessao, entrada, usuario)


@rotas.put(
    "/{iid}/arquivos/{aid}/partes/{numero}",
    response_model=ParteSaida,
    openapi_extra=_CORPO_BINARIO,
)
def enviar_parte(
    sessao: SessaoDoPedido,
    usuario: QuemImporta,
    iid: UUID,
    aid: UUID,
    numero: Annotated[int, Path(ge=1, le=regra.numero_de_partes(regra.TAMANHO_MAXIMO))],
    corpo: Corpo,
    x_parte_sha256: Annotated[
        str | None,
        Header(description="Obrigatório: o SHA-256 da parte, em hexadecimal minúsculo."),
    ] = None,
):  # noqa: ANN201
    """Recebe uma parte e a lê na hora (enviar, subir pedaço, upload em partes).

    A repetida com o mesmo hash não muda nada.
    """
    return casos.receber_parte(sessao, iid, aid, numero, corpo, x_parte_sha256, usuario)


@rotas.get("/{iid}", response_model=ImportacaoBrutaSaida)
def consultar(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID):  # noqa: ANN201
    """Consulta o andamento de cada arquivo (progresso, retomada, situação do envio)."""
    return casos.consultar(sessao, iid)


@rotas.post("/{iid}/aplicacao", response_model=ImportacaoBrutaSaida)
def aplicar(sessao: SessaoDoPedido, usuario: QuemImporta, iid: UUID):  # noqa: ANN201
    """Aplica o resultado guardado da simulação (confirmar, gravar, um clique sem reenvio)."""
    return casos.aplicar(sessao, iid, usuario)
