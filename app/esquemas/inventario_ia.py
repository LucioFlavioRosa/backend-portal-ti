"""Inventário de Agentes de IA: o que a página Arquivos recebe (importações e tipos de arquivo).

As formas seguem `inventario-ia/contrato/openapi.yaml`, com o erro e os nomes do portal
(`PENDENCIAS.md`, IA-V3). Nenhum campo traz o conteúdo de linha do arquivo (IA-D3, CA-19).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

TipoDeArquivo = Literal[
    "inventario_agentes",
    "declarativos_agentes",
    "declarativos_usuarios",
    "declarativos_usuarios_agentes",
    "usuarios_ativos",
    "consumo_ambiente",
    "consumo_agente",
    "consumo_usuario",
    "classificacao_base360",
]
Estado = Literal[
    "recebido",
    "validando",
    "aguardando_confirmacao",
    "processando",
    "concluido",
    "rejeitado",
    "cancelado",
    "falhou",
]
SituacaoDaFonte = Literal["carregado", "carregado_com_aviso", "nao_enviado", "desatualizado"]


class AvisoSaida(BaseModel):
    """Aviso da importação (alerta, qualidade, confirmação); `linhas` nulo vale pelo arquivo todo."""

    codigo: str
    mensagem: str
    linhas: int | None = None
    exige_confirmacao: bool


class LinhaRejeitada(BaseModel):
    """Linha rejeitada (erro, recusa, linha inválida): número do registro e motivo, sem conteúdo."""

    linha: int
    motivo: str


class ImportacaoSaida(BaseModel):
    """Uma importação (envio, carga, ficha): estado, contagens, avisos, até 100 erros, original."""

    id: UUID
    tipo_arquivo: TipoDeArquivo | None
    nome_arquivo: str
    tamanho_bytes: int
    sha256: str
    data_referencia: date
    periodo_inicio: date | None = None
    periodo_fim: date | None = None
    status: Estado
    motivo_rejeicao: str | None = None
    mensagem: str | None = None
    ativa: bool
    linhas_lidas: int | None = None
    linhas_importadas: int | None = None
    linhas_rejeitadas: int | None = None
    avisos: list[AvisoSaida]
    erros: list[LinhaRejeitada]
    #: Nome de quem enviou, pela conta do portal (IA-V14).
    enviado_por: str
    enviado_em: datetime
    processado_em: datetime | None = None


class PaginaDeImportacoes(BaseModel):
    """Histórico paginado de importações (lista, página, envios), da mais recente à mais antiga."""

    itens: list[ImportacaoSaida]
    total: int
    pagina: int
    tamanho: int


class TipoDeArquivoSaida(BaseModel):
    """Um dos nove tipos de arquivo (fonte, export, relatório) com situação e importação ativa."""

    tipo_arquivo: TipoDeArquivo
    nome: str
    descricao: str
    extensoes: list[str]
    #: Colunas que identificam o tipo pelo cabeçalho; vazia no HTML do Base360.
    assinatura: list[str]
    situacao: SituacaoDaFonte
    importacao_ativa: ImportacaoSaida | None = None
