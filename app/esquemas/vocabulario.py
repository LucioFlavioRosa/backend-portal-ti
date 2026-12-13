"""O que a tela recebe de dicionários e perguntas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _DoBanco(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class FuncaoParaEscolher(BaseModel):
    id: str
    nome: str
    bloco: str
    grupo: str | None


class ItemDeDicionario(_DoBanco):
    codigo: str
    rotulo: str
    descricao: str | None


class NaturezaSaida(ItemDeDicionario):
    rotulo_curto: str


class GestaoSaida(ItemDeDicionario):
    rotulo_curto: str
    fora_da_ti: bool


class CamadaSaida(ItemDeDicionario):
    subtitulo: str | None


class HospedagemSaida(ItemDeDicionario):
    subtitulo: str | None
    e_pendencia: bool


class SituacaoSaida(ItemDeDicionario):
    conta_na_base: bool


class CriticidadeSaida(ItemDeDicionario):
    faixa: int


class ToleranciaSaida(ItemDeDicionario):
    horas: int


class ProfundidadeSaida(ItemDeDicionario):
    nivel: int
    meses_do_selo: int
    tempo_estimado: str | None


class RadarSaida(ItemDeDicionario):
    gravidade: int


class TermoDoGlossarioSaida(_DoBanco):
    grupo: str
    termo: str
    definicao: str


class DicionariosSaida(BaseModel):
    naturezas: list[NaturezaSaida]
    gestoes: list[GestaoSaida]
    camadas: list[CamadaSaida]
    hospedagens: list[HospedagemSaida]
    situacoes: list[SituacaoSaida]
    criticidades: list[CriticidadeSaida]
    tolerancias: list[ToleranciaSaida]
    profundidades: list[ProfundidadeSaida]
    tipos_de_tecnologia: list[ItemDeDicionario]
    radar: list[RadarSaida]
    glossario: list[TermoDoGlossarioSaida]
    #: Como a ligação de dados integra, na ordem do modal.
    meios_de_integracao: list[str]
    #: Com que frequência os dados passam, na ordem do modal.
    frequencias: list[str]


class DispensaSaida(_DoBanco):
    por: str
    codigo: str
    motivo: str


class VarianteSaida(_DoBanco):
    por: str
    codigo: str
    texto: str | None
    dica: str | None


class PerguntaSaida(_DoBanco):
    id: str
    camada: int
    secao: str
    texto: str
    nivel: str
    opcional_na_basica: bool
    tipo_resposta: str
    tipo_dependencia: str | None
    opcoes: list[str] | None
    dica: str | None
    exemplo: str | None
    so_para_naturezas: list[str] | None
    ordem: int
    dispensas: list[DispensaSaida]
    variantes: list[VarianteSaida]
    #: O nome do texto livre que acompanha a resposta, quando a pergunta tem um.
    rotulo_do_complemento: str | None = None
    #: As opções que o registro oferece, quando são menos que `opcoes`; nulo, valem todas.
    opcoes_do_registro: list[str] | None = None
