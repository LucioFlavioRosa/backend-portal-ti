"""Entrada e saída do catálogo de tecnologias."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel

from app.esquemas.varredura import VarreduraSaida


class TecnologiaSaida(BaseModel):
    id: UUID
    nome: str
    tipo: str
    fabricante: str | None
    produto: str
    versao: str
    fim_suporte_padrao: date | None
    fim_suporte_estendido: date | None
    fonte_da_data: str
    situacao: str
    radar: str | None
    radar_fonte: str | None
    radar_decidido_em: datetime | None
    versao_registro: int
    n_ativos: int
    #: Sem ligação nenhuma, nem com ativo descontinuado: só então sai do catálogo (C3).
    pode_excluir: bool = False


class AtivoQueUsa(BaseModel):
    id: UUID
    nome: str
    criticidade: str | None
    situacao: str
    excecao_ate: date | None


class TecnologiaDetalhe(TecnologiaSaida):
    ativos: list[AtivoQueUsa]


class EdicaoDeTecnologiaSaida(TecnologiaSaida):
    #: Selos que estavam aprovados e caíram com a nova data.
    selos_que_mudam: int = 0


class PreChecagemEntrada(BaseModel):
    produto: str
    versao: str


class PreChecagemSaida(BaseModel):
    duplicado: str | None
    nome_de_ativo: str | None


class CadastroDeTecnologia(BaseModel):
    tipo: str
    fabricante: str | None = None
    produto: str
    versao: str
    fim_suporte_padrao: date | None = None
    fim_suporte_estendido: date | None = None
    fonte_da_data: str


class EdicaoDeTecnologia(BaseModel):
    versao_registro: int
    fim_suporte_padrao: date | None = None
    fim_suporte_estendido: date | None = None
    fonte_da_data: str | None = None


class RadarEdicao(BaseModel):
    versao_registro: int
    radar: str | None
    fonte: str = "Arquitetura"


class LigacaoDeTecnologias(BaseModel):
    """O conjunto inteiro. `versao` é a do ativo."""

    versao: int
    tecnologias: list[UUID]


class ExcecaoEntrada(BaseModel):
    tecnologia_id: UUID
    valida_ate: date
    justificativa: str


class ExcecaoSaida(BaseModel):
    id: UUID
    valida_ate: date
    justificativa: str
    aceita_por: str | None
    aceita_em: datetime


class ExcecaoSemLigacao(ExcecaoSaida):
    """Aceita antes de ligar a tecnologia: é o que libera uma proibida em ativo novo."""

    tecnologia_id: UUID
    tecnologia_nome: str


class TecnologiaDaFicha(BaseModel):
    id: UUID
    nome: str
    tipo: str
    fim_suporte_padrao: date | None
    fim_suporte_estendido: date | None
    situacao: str
    radar: str | None
    radar_fonte: str | None
    origem: str
    excecao: ExcecaoSaida | None
    #: Com `origem = varredura`: a fonte e a data da sugestão a confirmar.
    varredura: VarreduraSaida | None = None


class SuporteDoAtivo(BaseModel):
    situacao: str
    motivo: str
    radar: str | None
