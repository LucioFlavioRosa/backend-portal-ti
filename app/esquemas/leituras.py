"""As telas de leitura. Os nomes de cada quadro seguem o que o front já usa."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field


class AtivoDaBase(BaseModel):
    id: UUID
    nome: str
    descricao: str
    tipo: str
    situacao: str
    torre_id: str | None
    torre_nome: str | None
    n2_id: str | None
    n2_nome: str | None
    owner: str | None
    responsavel_tecnico: str | None
    responsavel_negocio: str | None
    cmdb_codigo: str | None
    criticidade: str | None
    tolerancia: str | None
    camada_arquitetura: str | None
    natureza: str | None
    natureza_confirmada: bool
    pai_id: UUID | None
    subtipo_extensao: str | None
    modelo_gestao: str | None
    profundidade: str | None
    hospedagens: list[str]
    hospedagem_confirmada: bool
    funcoes: list[str]
    completude: int
    pendencias: int
    divergencias_abertas: int
    selo: str
    suporte: str
    radar: str | None
    na_fila: bool
    critico: bool
    sem_responsavel: bool
    #: Sugestões da varredura que esperam confirmação (V2).
    a_confirmar: int = 0
    #: A medição de uso mais recente diz sem uso há mais de 90 dias (V3).
    sem_uso_90d: bool = False


class Numero(BaseModel):
    n: int
    ids: list[UUID]


class NumerosDoInicio(BaseModel):
    sistemas_em_uso: Numero
    na_fila: Numero
    sem_responsavel: Numero
    com_divergencia: Numero
    selo_aprovado: Numero
    selo_verificar: Numero
    selo_nunca: Numero
    reclassificacoes_pendentes: Numero
    criticos_sem_suporte: Numero
    completude_media: int
    #: Ativos com sugestão da varredura a confirmar, no recorte de quem vê (V2).
    sugestoes_da_varredura: Numero = Field(default_factory=lambda: Numero(n=0, ids=[]))


class IndicadorDoInicio(BaseModel):
    valor: str
    rotulo: str
    sub: str


class Sinal(BaseModel):
    chave: str
    n: int
    titulo: str
    texto: str
    ids: list[UUID]


class FichaACompletar(BaseModel):
    #: Torre e N2: pendência por grupo, nunca por pessoa (refinamento de campos, PR 7).
    grupo: str
    sistemas: list[UUID]
    n_sistemas: int
    completude: int
    itens: int
    #: A torre e o N2 do grupo, que distinguem dois grupos de mesmo nome (N2 homônimos de torres
    #: desativadas). `torre_id` é nulo em "Sem torre"; `n2_id` é nulo só sem N2, e segue
    #: preenchido no N2 de torre desativada.
    torre_id: str | None = None
    n2_id: str | None = None


class OndeRodaResumo(BaseModel):
    declarado: int
    proposta: int
    a_confirmar: int


class InicioSaida(BaseModel):
    numeros: NumerosDoInicio
    texto_base: str
    indicadores: list[IndicadorDoInicio]
    sinais: list[Sinal]
    fichas_a_completar: list[FichaACompletar]
    onde_roda: OndeRodaResumo
    vinculos: int


class FuncaoNoMapa(BaseModel):
    id: str
    nome: str
    nome_exibicao: str
    ordem: int
    n_ativos: int
    ativos: list[UUID]
    #: Só com `?impacto=`: `para`, `parcial` ou nulo.
    estado: str | None = None


class GrupoNoMapa(BaseModel):
    id: str
    nome: str
    ordem: int
    layout: dict
    funcoes: list[FuncaoNoMapa]


class BlocoNoMapa(BaseModel):
    id: str
    nome: str
    area: str
    ordem: int
    layout: dict
    n_ativos: int
    n_lacunas: int
    grupos: list[GrupoNoMapa]


class CapabilitiesSaida(BaseModel):
    total_funcoes: int
    funcoes_sem_sistema: int
    funcoes_com_varios: int
    total_vinculos: int
    blocos: list[BlocoNoMapa]
    #: Componentes técnicos: o bloco "Tecnologia (componentes de TI)", à parte do mapa.
    componentes: list[UUID] = Field(default_factory=list)


class AtivoMini(BaseModel):
    id: UUID
    nome: str
    status: str
    torre: str
    resp: str
    n2: str


class N2NaArvore(BaseModel):
    #: Identifica o quadro: nome e owner podem repetir entre torres.
    id: str
    n2: str
    owner: str
    n_ativos: int
    ativos: list[AtivoMini]


class TorreNaArvore(BaseModel):
    #: Nulo só em "Sem torre".
    id: str | None
    torre: str
    lider: str
    titulo: str
    nota: str
    bp: bool
    n_ativos: int
    n_sem_responsavel: int
    n2: list[N2NaArvore]
    sem_n2: list[AtivoMini]


class LiderNaArvore(BaseModel):
    nome: str
    cargo: str | None


class Arvore(BaseModel):
    #: A caixa fixa do topo; nula até alguém cadastrar.
    lider: LiderNaArvore | None
    #: Na ordem do cadastro; o grupo dos BPs e "Sem torre" por último.
    torres: list[TorreNaArvore]


class GrupoDaBase(BaseModel):
    chave: str
    rotulo: str
    vazio: bool
    n: int
    ativos: list[AtivoMini]


class Agrupado(BaseModel):
    por: str
    rotulo: str
    total: int
    grupos: list[GrupoDaBase]


class TechForBusinessSaida(BaseModel):
    """`org` devolve a árvore; os outros agrupamentos, os grupos."""

    arvore: Arvore | None
    agrupado: Agrupado | None


class CamadaNaMatriz(BaseModel):
    id: str
    nome: str
    sub: str


class HospedagemNaMatriz(BaseModel):
    id: str
    nome: str
    sub: str
    muted: bool


class CelulaOnde(BaseModel):
    camada: str
    host: str
    n: int
    ids: list[UUID]


class OndeRodaSaida(BaseModel):
    total: int
    camadas: list[CamadaNaMatriz]
    hosts: list[HospedagemNaMatriz]
    celulas: list[CelulaOnde]
    resumo: OndeRodaResumo
    texto: str


class Rotulo(BaseModel):
    id: str
    rotulo: str


class CelulaRisco(BaseModel):
    criticidade: str
    suporte: str
    n: int
    ids: list[UUID]
    quente: bool


class AtivoNoRisco(BaseModel):
    id: UUID
    nome: str
    criticidade: str | None
    com_excecao: bool


class LinhaDoTempo(BaseModel):
    tecnologia_id: UUID
    nome: str
    tipo: str
    status: str
    radar: str | None
    padrao: date | None
    est: date | None
    sistemas: list[UUID]
    criticos: list[UUID]
    ativos: list[AtivoNoRisco]


class Tempo(BaseModel):
    hoje: date
    inicio: date
    fim: date
    linhas: list[LinhaDoTempo]
    proximos_12m: list[UUID]


class RiscoSaida(BaseModel):
    frase: str
    base: int
    nao_se_aplica: int
    linhas: list[Rotulo]
    colunas: list[Rotulo]
    celulas: list[CelulaRisco]
    criticos_sem_suporte: list[UUID]
    sem_dado: list[UUID]
    com_excecao: list[UUID]
    linha_do_tempo: Tempo


class ItemNaPlataforma(BaseModel):
    id: UUID
    nome: str
    situacao: str
    riscos: list[str]


class GrupoNaPlataforma(BaseModel):
    chave: str
    rotulo: str
    itens: list[ItemNaPlataforma]


class PlataformaSaida(BaseModel):
    id: UUID
    nome: str
    natureza: str | None
    hospedagens: list[str]
    responsavel_tecnico: str | None
    n_itens: int
    grupos: list[GrupoNaPlataforma]


class PlataformasSaida(BaseModel):
    n_plataformas: int
    n_itens: int
    n_com_risco: int
    plataformas: list[PlataformaSaida]


class ItemRadar(BaseModel):
    id: UUID
    nome: str
    tipo: str
    tipo_rotulo: str
    radar: str | None
    radar_fonte: str | None
    decidido: bool
    status: str
    n_ativos: int
    posicao: int | None


class AnelRadar(BaseModel):
    radar: str
    rotulo: str
    descricao: str
    itens: list[ItemRadar]


class PadroesEmUso(BaseModel):
    fora: list[UUID]
    proibido: list[UUID]
    criticos: list[UUID]


class PadroesSaida(BaseModel):
    frase: str
    sub: str
    aneis: list[AnelRadar]
    sem_posicao: list[ItemRadar]
    n_proposta: int
    n_sem_posicao: int
    padroes_em_uso: PadroesEmUso


class IndicadorDaAvaliacao(BaseModel):
    label: str
    nivel: str
    nota: str
    n_base: int
    n_ok: int
    n_falta: int
    pct: int
    ids_ok: list[UUID]
    ids_falta: list[UUID]


class AtividadeDaAvaliacao(BaseModel):
    en: str
    pt: str
    objetivo: str
    base: int
    ok: int
    pct: int
    indicadores: list[IndicadorDaAvaliacao]


class PontoDestaque(BaseModel):
    label: str
    n: str
    txt: str
    cta: str
    atividade: str
    indicador: str
    ids_falta: list[UUID]


class Destaques(BaseModel):
    kicker: str
    headline: str
    sub: str
    pontos: list[PontoDestaque]


class AvaliacaoSaida(BaseModel):
    texto_base: str
    destaques: Destaques
    atividades: list[AtividadeDaAvaliacao]


class ResultadoDaBusca(BaseModel):
    id: UUID
    nome: str
    descricao: str
    resp: str
    n2: str
    owner: str
    torre: str
    status: str


class BuscaSaida(BaseModel):
    q: str
    total: int
    resultados: list[ResultadoDaBusca]


class MinhaFicha(BaseModel):
    id: UUID
    nome: str
    #: Responsável técnico ou de negócio.
    papel: str
    completude: int
    pendencias: int


class MinhasFichasSaida(BaseModel):
    fichas: list[MinhaFicha]
