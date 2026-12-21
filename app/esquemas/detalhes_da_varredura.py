"""Detalhes da varredura (D1): o que a ficha e o modal leem. Não há escrita pela API."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import BaseModel


class ResumoDaFonteNaFicha(BaseModel):
    """O bastante para a tela mostrar ou esconder o botão."""

    coletado_em: date
    ligacoes: int
    objetos: int


class DetalhesNaFicha(BaseModel):
    databricks: ResumoDaFonteNaFicha | None = None
    #: Os recursos da Azure; `ligacoes` conta os grupos de recursos.
    azure: ResumoDaFonteNaFicha | None = None


class OutraPonta(BaseModel):
    id: UUID
    nome: str


class LigacaoDosDetalhes(BaseModel):
    ligacao: str
    #: A outra ponta, vista deste ativo: no Databricks, o sistema; no sistema, o Databricks.
    outro: OutraPonta | None
    #: Os objetos da fonte: no Databricks catalogo, schema, tabela, view, job, pipeline,
    #: conexao, volume; na Azure web_app, vm, banco, aks, storage, recurso.
    contagens: dict[str, int]
    ultima_atualizacao: date | None


class ResumoDosDetalhes(BaseModel):
    coletado_em: date | None
    ligacoes: list[LigacaoDosDetalhes]


class ObjetoDosDetalhes(BaseModel):
    ligacao: str
    objeto: str
    schema_pai: str | None
    nome: str
    ambiente: str | None
    atualizado_ou_executado_em: date | None
    execucoes_90d: int | None
    ultimo_resultado: str | None
    acessos_90d: int | None
    pessoas_90d: int | None
    servicos_90d: int | None
    detalhe: str | None
    #: Do `detalhe`: a tabela com tag de dado pessoal leva o selo; o volume mostra o storage.
    dado_pessoal: bool
    storage: str | None
    #: leitura, escrita ou leitura_e_escrita na coleta; nulo quando não se sabe.
    sentido: str | None = None


class PaginaDeObjetos(BaseModel):
    itens: list[ObjetoDosDetalhes]
    total: int
    pagina: int
