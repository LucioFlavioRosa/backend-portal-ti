"""Entrada e saída do registro e da ficha."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ListaDeAreas = Annotated[list[UUID], Field(min_length=1)]


class IdentificacaoEntrada(BaseModel):
    nome: str
    descricao: str = ""
    instancia_propria: bool = False


class DuplicadoParecido(BaseModel):
    id: UUID
    nome: str
    torre: str | None


class AvisosDaIdentificacao(BaseModel):
    duplicado_parecido: list[DuplicadoParecido]
    parece_tecnologia: list[str]


class IdentificacaoSaida(BaseModel):
    ok: bool
    bloqueio: str | None = None
    avisos: AvisosDaIdentificacao


class FunilEntrada(BaseModel):
    respostas_do_registro: dict[str, str | None]
    antes: dict[str, str | None] | None = None
    ultima: str | None = None


class DescartadasSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pergunta: str
    valor: str
    naturezas: list[str]


class FunilSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    possiveis: list[str]
    total: int
    natureza: str | None
    porque: str | None
    falta: str | None
    confirmar: str | None
    descartadas_pela_ultima: DescartadasSaida | None
    pede_produto_digital: bool


class ProfundidadeEntrada(BaseModel):
    triagem: list[str]


class PerguntasPrevistas(BaseModel):
    camada_1: int
    intermediaria: int
    profunda: int


class ProfundidadeSaida(BaseModel):
    profundidade: str
    perguntas_previstas: PerguntasPrevistas
    tempo_estimado: str | None
    meses_do_selo: int


class RegistroDeAtivo(BaseModel):
    """O que o assistente manda. A natureza não vem daqui: o servidor recalcula."""

    nome: str
    descricao: str
    instancia_propria: bool = False
    respostas_do_registro: dict[str, str | None]
    modelo_gestao: str
    areas: ListaDeAreas
    produto: dict[str, str] = {}
    triagem: list[str]
    torre_id: str | None = None


class PaisagemEdicao(BaseModel):
    """O que não está aqui fica em `model_extra`: quem recusa, com a frase, é o caso de uso."""

    model_config = ConfigDict(extra="allow")

    versao: int
    descricao: str | None = None
    situacao: str | None = None
    cmdb_codigo: str | None = None
    criticidade: str | None = None
    tolerancia: str | None = None
    torre_id: str | None = None
    n2_id: str | None = None
    responsavel_tecnico_id: UUID | None = None
    responsavel_negocio_id: UUID | None = None
    areas: list[UUID] | None = None


class FuncoesEdicao(BaseModel):
    versao: int
    funcoes: list[str]
    funcoes_confirmadas: bool


class HospedagemEdicao(BaseModel):
    versao: int
    hospedagens: Annotated[list[str], Field(min_length=1)]
    hospedagem_confirmada: bool


class VersaoEntrada(BaseModel):
    versao: int


class AtivoResumo(BaseModel):
    id: UUID
    nome: str
    natureza: str | None
    torre_id: str | None
    situacao: str
    camada_arquitetura: str | None


class ClassificacaoSaida(BaseModel):
    natureza: str | None
    natureza_confirmada: bool
    pai_id: UUID | None
    parte_de_id: UUID | None
    subtipo_extensao: str | None
    produto_digital: bool
    modelo_gestao: str | None
    gestao_confirmada: bool
    profundidade: str | None
    origem: str | None
    respostas_do_registro: dict
    pai_nome: str | None = None


class TriagemSaida(BaseModel):
    respostas: list[str]
    origens: list[str]
    profundidade: str
    respondida_em: datetime


class AreaDoAtivo(BaseModel):
    id: UUID
    nome: str
    principal: bool


class PaisagemSaida(BaseModel):
    descricao: str
    situacao: str
    torre_id: str | None
    n2_id: str | None
    responsavel_tecnico_id: UUID | None
    responsavel_negocio_id: UUID | None
    responsavel_tecnico_nome: str | None = None
    responsavel_negocio_nome: str | None = None
    ferramenta_da_automacao: str | None = None
    #: É uma resposta (`a3`), com a versão dela: grava em `PUT .../respostas/a3`.
    ferramenta_da_automacao_versao: int = 0
    opcoes_da_ferramenta: list[str] = []
    cmdb_codigo: str | None
    criticidade: str | None
    criticidade_origem: str | None
    tolerancia: str | None
    tolerancia_origem: str | None
    areas: list[AreaDoAtivo]
    hospedagens: list[str]
    hospedagem_confirmada: bool
    funcoes: list[str]
    funcoes_confirmadas: bool


class CampoDaCamada1(BaseModel):
    chave: str
    nome: str
    situacao: str
    quem_responde: str


class EvidenciaSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    pergunta_id: str
    nome: str
    tamanho: int
    tipo_mime: str
    enviada_em: datetime


class RespostaEdicao(BaseModel):
    """`versao` é a da resposta; 0 quando ela ainda não existe."""

    valor: str | None = None
    nao_sei: bool = False
    versao: int


class PerguntaDaFicha(BaseModel):
    id: str
    texto: str
    nivel: str
    tipo_resposta: str
    tipo_dependencia: str | None
    opcoes: list[str] | None
    dica: str | None
    exemplo: str | None
    obrigatoria: bool
    opcional: bool
    motivo_da_dispensa: str | None
    resposta: str | None = None
    origem: str | None = None
    derivada_de: str | None = None
    nao_sei: bool = False
    versao: int = 0
    evidencias: list[EvidenciaSaida] = []


class CamadaDaFichaSaida(BaseModel):
    numero: int
    secao: str
    titulo: str
    quem_responde: str
    por_que: str
    perguntas: list[PerguntaDaFicha]


class Pendencia(BaseModel):
    tipo: str
    chave: str
    texto: str


class SeloSaida(BaseModel):
    estado: str = "nunca"
    motivos: list[str] = []
    vence_em: str | None = None


class DependenciasSaida(BaseModel):
    recebe: list[dict] = []
    envia: list[dict] = []
    depende_de: list[dict] = []
    derruba: list[dict] = []
    externos: list[dict] = []


class PermissoesDaFicha(BaseModel):
    """A tela esconde o que não pode; quem decide de verdade continua sendo a escrita."""

    editar_ficha: bool
    definir_responsaveis: bool


class Ficha(BaseModel):
    id: UUID
    codigo: str
    nome: str
    tipo: str
    versao: int
    na_fila: bool
    motivo_da_fila: str | None
    camada_arquitetura: str | None
    classificacao: ClassificacaoSaida
    triagem: TriagemSaida | None
    paisagem: PaisagemSaida
    camada_1: list[CampoDaCamada1]
    camadas: list[CamadaDaFichaSaida]
    pendencias: list[Pendencia]
    completude: float
    divergencias: list[dict] = []
    selo: SeloSaida = SeloSaida()
    tecnologias: list[dict] = []
    dependencias: DependenciasSaida = DependenciasSaida()
    reclassificacao_pendente: dict | None = None
    permissoes: PermissoesDaFicha
    #: Em bytes. A tela confere antes de enviar; os limites são configuração do ambiente.
    tamanho_maximo_da_evidencia: int
    tamanho_maximo_da_planilha: int


class ItemDoHistorico(BaseModel):
    tipo: str
    texto: str
    campo: str | None = None
    valor_anterior: str | None = None
    valor_novo: str | None = None
    por: str | None = None
    ocorrido_em: datetime
