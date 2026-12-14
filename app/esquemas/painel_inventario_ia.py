"""Inventário de Agentes de IA: o que a visão geral, os temas e o detalhe de consumo devolvem.

As formas seguem `inventario-ia/contrato/openapi.yaml` (`Painel`, `Tema*`, `ConsumoDetalhe`).
Nenhum campo traz instrução de agente nem e-mail (IA-D3, IA-D9).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, create_model

from app.dominio import painel_do_inventario_ia as regra
from app.esquemas.inventario_ia import SituacaoDaFonte, TipoDeArquivo

Tema = Literal["origem", "classificacao", "adocao", "consumo"]
TipoDeDetalhe = Literal["dia", "modelo", "recurso"]
TipoDeItem = Literal["Agente", "Fluxo"]
Origem = Literal["tenant", "catalogo", "fora_inventario"]
StatusDoItem = Literal["Available", "Draft", "Not activated", "Sem cadastro"]
CodigoDeAlerta = Literal[
    "sem_dono",
    "sp_sem_dono",
    "consumo_alto",
    "sem_uso",
    "parado_90d",
    "fora_inventario",
    "sem_descricao",
    "desativacao",
]
CodigoDeCapacidade = Literal["codigo", "imagens", "sharepoint", "arquivos", "acoes"]
CodigoDeLacuna = Literal["sem_sensibilidade", "sem_uso_antigo", "nome_repetido", "sem_instrucoes"]
Severidade = Literal["alta", "media", "baixa"]
Recorte = Literal["confirmado", "recortado"]
OrigemDoResponsavel = Literal["portal", "inventario", "consumo"]
TipoDeEvento = Literal[
    "responsavel_definido", "revisao_solicitada", "desativacao_marcada", "desativacao_desfeita"
]


#: Indicadores do contrato, pelo tipo do valor; nulo quando falta o arquivo de que dependem.
_INDICADORES = {
    int: """registros_inventario catalogo_externo internos internos_rascunho internos_com_uso
        internos_sem_uso internos_usados_30d internos_sem_dono donos_distintos criados_no_ano
        itens_consolidados fora_do_inventario confirmados_criterio_c recortados
        fluxos_power_automate usuarios_ativos sessoes agentes_declarativos_ativos
        respostas_declarativos declarativos_com_um_usuario itens_com_consumo itens_com_cobranca""",
    float: """pct_internos_com_uso pct_internos_sem_uso pct_internos_sem_dono
        pct_sessoes_maior_usuario creditos_faturados creditos_nao_faturados pct_faturado_top3
        creditos_tenant pico_diario pct_pico_diario""",
    date: "dia_do_pico",
}

Indicadores = create_model(
    "Indicadores",
    __doc__="Números do topo das telas (indicadores, KPIs, totais); nulo quando falta o arquivo.",
    **{nome: (tipo | None, None) for tipo, nomes in _INDICADORES.items() for nome in nomes.split()},
)


class PlataformaLinha(BaseModel):
    """Barra de plataforma (Copilot Studio, Agent Builder, catálogo) com status e filtro."""

    plataforma: str
    total: int
    disponiveis: int
    rascunhos: int
    nao_ativados: int
    com_uso: int
    sem_dono: int
    filtro: dict[str, str]


class CriacaoMensalLinha(BaseModel):
    """Agentes criados por mês e plataforma (criação, evolução, linha do tempo)."""

    mes: str
    plataforma: str
    agentes: int


class FunilEtapa(BaseModel):
    """Etapa do funil do inventário ao critério C (funil, recorte, confirmação)."""

    ordem: int
    etapa: str
    agentes: int
    filtro: dict[str, str]


class CategoriaLinha(BaseModel):
    """Categoria do Base360 por eixo de valor (classificação, categoria, eixo)."""

    categoria: str
    eficiencia_processos: int
    assistente_pessoal: int
    produtos_inteligentes: int
    total: int
    filtro: dict[str, str]


class LacunaLinha(BaseModel):
    """Lacuna de governança; `pct` sobre os criados no tenant (lacuna, falta, risco)."""

    lacuna: str
    agentes: int
    pct: float
    filtro: dict[str, str]


class CapacidadeLinha(BaseModel):
    """Capacidade usada pelos agentes do tenant (capacidade, recurso, conector)."""

    codigo: CodigoDeCapacidade
    capacidade: str
    agentes: int
    filtro: dict[str, str]


class AdocaoLinha(BaseModel):
    """Agente declarativo mais usado (adoção, uso, respostas, ranking)."""

    agent_id: str
    nome: str | None
    tipo_criador: str | None
    usuarios: int
    respostas: int
    no_inventario: bool
    chave_item: str


class EmpresaLinha(BaseModel):
    """Empresa pelo domínio do e-mail: criados, usuários e sessões (empresa, domínio, filial)."""

    empresa: str
    agentes_criados: int
    usuarios_ativos: int
    sessoes: int
    filtro: dict[str, str]


class ConsumoDiaLinha(BaseModel):
    """Créditos consumidos no dia pelo tenant (consumo diário, pré-pago, pay-as-you-go)."""

    data_uso: date
    pre_pago: float
    pay_as_you_go: float


class ConsumoGrupoLinha(BaseModel):
    """Créditos por modelo de IA ou recurso cobrado (modelo, recurso, agrupamento)."""

    nome: str
    faturados: float
    nao_faturados: float
    agentes: int


class ConsumoAgenteLinha(BaseModel):
    """Créditos de um agente (ranking, top agentes, consumo por agente)."""

    pos: int | None = None
    agente: str | None
    agent_id: str
    chave_item: str | None
    ambiente: str | None
    faturados: float
    nao_faturados: float


class ConsumoAmbienteLinha(BaseModel):
    """Créditos de um ambiente num dia (ambiente, environment, detalhe do dia)."""

    ambiente: str
    pre_pago: float
    pay_as_you_go: float


class DiaDeConsumo(BaseModel):
    """Dia com o total consumido, para escolher o detalhe (dia, pico, seleção)."""

    data_uso: date
    total: float


class ItemResumo(BaseModel):
    """Item na lista ou num destaque (agente, fluxo, resumo, linha da lista), sem e-mail."""

    chave_item: str
    tipo: TipoDeItem
    origem: Origem
    nome: str | None
    plataforma: str
    status: StatusDoItem
    empresa: str | None
    fornecedor: str | None
    criado_em: datetime | None
    ultimo_uso: date | None
    dias_sem_uso: int | None
    usuarios_ativos: int
    total_sessoes: int
    creditos_faturados: float
    alertas: list[CodigoDeAlerta]


class FonteSituacao(BaseModel):
    """Situação de um tipo de arquivo no painel (fonte, carga, desatualizado)."""

    tipo_arquivo: TipoDeArquivo
    nome: str
    situacao: SituacaoDaFonte
    data_referencia: date | None


#: Campo de lista dos gráficos e temas -> o modelo de cada linha.
_LINHAS: dict[str, type[BaseModel]] = {
    "plataformas": PlataformaLinha,
    "criacao_mensal": CriacaoMensalLinha,
    "funil": FunilEtapa,
    "categorias": CategoriaLinha,
    "lacunas": LacunaLinha,
    "capacidades": CapacidadeLinha,
    "adocao_top": AdocaoLinha,
    "empresas": EmpresaLinha,
    "consumo_diario": ConsumoDiaLinha,
    "consumo_por_modelo": ConsumoGrupoLinha,
    "consumo_por_recurso": ConsumoGrupoLinha,
    "dias_maior_consumo": DiaDeConsumo,
    "top_agentes": ConsumoAgenteLinha,
    "por_modelo": ConsumoGrupoLinha,
    "por_recurso": ConsumoGrupoLinha,
    "recentes": ItemResumo,
    "mais_sessoes": ItemResumo,
}


def _listas(campos: Iterable[str]) -> dict[str, Any]:
    return {campo: (list[_LINHAS[campo]], ...) for campo in campos}


Graficos = create_model(
    "Graficos",
    __doc__="Os onze conjuntos de dados dos gráficos da visão geral (gráficos, barras, séries).",
    **_listas(regra.GRAFICOS),
)


class Painel(BaseModel):
    """Visão geral do inventário de IA (painel, dashboard, resumo, visão geral)."""

    data_referencia: date | None
    indicadores: Indicadores  # type: ignore[valid-type]
    graficos: Graficos  # type: ignore[valid-type]
    fontes: list[FonteSituacao]


def _tema(nome: str, resumo: str) -> type[BaseModel]:
    return create_model(
        f"Tema{nome.capitalize()}",
        __doc__=resumo,
        tema=(Literal[nome], ...),  # type: ignore[valid-type]
        indicadores=(Indicadores, ...),
        **_listas(regra.TEMAS[nome]),
    )


TemaOrigem = _tema(
    "origem",
    "Página de tema origem: criação e plataformas (origem, recentes, criação, plataforma).",
)
TemaClassificacao = _tema(
    "classificacao",
    "Tema classificação: funil e categorias (classificação, critério C, Base360, categoria).",
)
TemaAdocao = _tema(
    "adocao", "Tema adoção: agentes, empresas e sessões (adoção, uso, engajamento, sessões)."
)
TemaConsumo = _tema(
    "consumo",
    "Tema consumo: créditos por dia, agente e modelo (consumo, custo, créditos, faturamento).",
)


class ConsumoDetalhe(BaseModel):
    """Quadro de detalhe do consumo (detalhe, drill-down, dia, modelo, recurso)."""

    tipo: TipoDeDetalhe
    valor: str
    #: Preenchido quando `tipo=dia`; vazio nos outros.
    ambientes: list[ConsumoAmbienteLinha] = []
    #: Preenchido quando `tipo=modelo` ou `tipo=recurso`; vazio no dia.
    agentes: list[ConsumoAgenteLinha] = []
