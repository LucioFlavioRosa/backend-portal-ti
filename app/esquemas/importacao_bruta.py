"""Importação bruta da varredura: criar, enviar as partes, consultar e aplicar."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.dominio import arquivo_bruto as regra
from app.esquemas.importacao_da_varredura import ImportacaoSaida

Fonte = Literal["databricks", "azure", "entra", "illumio"]
SituacaoDoArquivo = Literal[
    "aguardando", "recebendo", "lido", "nao_usado", "repetido", "recusado", "falhou"
]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


def _cabe_em_bytes(cabecalho: str) -> str:
    # O teto é em bytes, e não em caracteres: cem cabeçalhos cabem no corpo de 1 MB.
    if len(cabecalho.encode("utf-8")) > regra.CABECALHO_MAXIMO:
        raise ValueError(
            f"A primeira linha passa de {regra.CABECALHO_MAXIMO // 1024} KB. Confira se o "
            "arquivo é um CSV da coleta."
        )
    return cabecalho


class ArquivoEntrada(BaseModel):
    """Descreve um arquivo escolhido na tela (seleção, metadados), sem o conteúdo."""

    nome: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    tamanho: Annotated[int, Field(ge=1, le=regra.TAMANHO_MAXIMO)]
    #: A primeira linha do arquivo, sem a quebra de linha.
    cabecalho: Annotated[
        str,
        StringConstraints(min_length=1, max_length=regra.CABECALHO_MAXIMO),
        AfterValidator(_cabe_em_bytes),
    ]
    #: SHA-256 dos hashes das partes (`arquivo_bruto.hash_do_arquivo`).
    sha256: Sha256
    coletado_em: date | None = None


class ImportacaoBrutaEntrada(BaseModel):
    """Pede uma importação bruta (criar, começar o envio) com os arquivos de uma coleta."""

    arquivos: Annotated[
        list[ArquivoEntrada], Field(min_length=1, max_length=regra.ARQUIVOS_POR_IMPORTACAO)
    ]
    #: A data da coleta de todos os arquivos que não trazem a sua.
    coletado_em: date | None = None


class AplicadoAntes(BaseModel):
    """Avisa que o mesmo arquivo já entrou numa importação aplicada (repetição, já aplicado)."""

    nome: str
    aplicada_em: datetime


class ArquivoSaida(BaseModel):
    """Mostra um arquivo da importação bruta e o andamento do envio (partes, retomada)."""

    id: UUID
    nome: str
    tamanho: int
    tipo: str | None
    fonte: Fonte | None
    usado: bool
    situacao: SituacaoDoArquivo
    motivo: str | None = None
    repetido_de: str | None = None
    aplicado_antes: AplicadoAntes | None = None
    coletado_em: date | None = None
    partes: int
    recebidas: int
    #: A parte a enviar agora; nula quando não há parte a enviar.
    proxima_parte: int | None
    #: Linhas de dado lidas até agora, sem o cabeçalho.
    linhas: int


class ParteSaida(ArquivoSaida):
    """Responde a uma parte (recibo, andamento) com o arquivo e a situação da importação."""

    situacao_da_importacao: Literal["recebendo", "simulada", "aplicada", "falhou"]


class ImportacaoBrutaSaida(ImportacaoSaida):
    """Mostra a importação bruta (andamento, resultado) com cada arquivo e o seu envio."""

    arquivos: list[ArquivoSaida]
