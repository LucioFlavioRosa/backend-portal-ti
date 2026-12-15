"""Inventário de Agentes de IA: lista, opções de filtro, ficha e alertas dos itens.

As formas seguem `inventario-ia/contrato/openapi.yaml` (`PaginaItens`, `FiltrosItens`,
`ItemFicha`, `AlertaResumo`). O e-mail do responsável só sai na ficha (IA-D9); as instruções
dos agentes não saem em resposta nenhuma (IA-D3).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, create_model

from app.esquemas.organizacao import EmailObrigatorio
from app.esquemas.painel_inventario_ia import (
    CodigoDeAlerta,
    CodigoDeCapacidade,
    CodigoDeLacuna,
    ItemResumo,
    Origem,
    OrigemDoResponsavel,
    Recorte,
    Severidade,
    StatusDoItem,
    TipoDeEvento,
    TipoDeItem,
)

_Texto = Annotated[str, Field(max_length=200)]
#: O mesmo teto da página das outras listas (`Pagina`, em `app.api.parametros`).
PAGINA_MAXIMA = 100_000

#: Filtros de `GET /itens` e da exportação (contrato `Filtro*`): nome -> tipo; todos opcionais.
_FILTROS_DA_LISTA: dict[str, Any] = {
    "q": _Texto,
    "tipo": TipoDeItem,
    "origem": _Texto,
    "plataforma": _Texto,
    "status": StatusDoItem,
    "empresa": _Texto,
    "uso": Literal["com", "sem"],
    "consumo": Literal["com"],
    "alerta": CodigoDeAlerta,
    "lacuna": CodigoDeLacuna,
    "capacidade": CodigoDeCapacidade,
    "categoria": _Texto,
    "recorte": Recorte,
    "mes": Annotated[str, Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
}

#: Nomes dos filtros, na ordem do contrato.
FILTROS_DA_LISTA = tuple(_FILTROS_DA_LISTA)
Ordenar = Literal["total_sessoes", "nome", "ultimo_uso", "usuarios_ativos", "creditos_faturados"]

FiltroDaLista = create_model(
    "FiltroDaLista",
    __doc__="Filtros e ordem da lista de itens, combinados com E (filtro, busca, ordenação).",
    ordenar=(Ordenar, "total_sessoes"),
    direcao=(Literal["asc", "desc"] | None, None),
    **{nome: (tipo | None, None) for nome, tipo in _FILTROS_DA_LISTA.items()},
)
ConsultaDaLista = create_model(
    "ConsultaDaLista",
    __base__=FiltroDaLista,
    __doc__="Filtros, ordem e página da lista de itens (consulta, página, paginação, busca).",
    pagina=(int, Field(1, ge=1, le=PAGINA_MAXIMA)),
    tamanho=(int, Field(10, ge=1, le=100)),
)


class PaginaItens(BaseModel):
    """Página da lista de itens (lista, busca, paginação, inventário de agentes)."""

    itens: list[ItemResumo]
    total: int
    pagina: int
    tamanho: int


class OpcaoFiltro(BaseModel):
    """Opção de uma caixa de seleção, com o total de itens (opção, filtro, contagem)."""

    valor: str
    rotulo: str | None = None
    total: int


class FiltrosItens(BaseModel):
    """Opções das caixas de seleção da lista (filtros, opções, facetas, seleção)."""

    tipos: list[OpcaoFiltro]
    plataformas: list[OpcaoFiltro]
    status: list[OpcaoFiltro]
    empresas: list[OpcaoFiltro]
    categorias: list[OpcaoFiltro]
    alertas: list[OpcaoFiltro]


class AlertaDoItem(BaseModel):
    """Alerta que vale para um item na ficha (alerta, risco, pendência, severidade)."""

    codigo: CodigoDeAlerta
    nome: str
    severidade: Severidade
    regra: str


class AlertaResumo(AlertaDoItem):
    """Regra de alerta com o total de itens (alertas, regras, severidade, contagem)."""

    total: int


class Evento(BaseModel):
    """Registro do histórico de governança do item (evento, histórico, auditoria, trilha)."""

    id: int
    tipo: TipoDeEvento
    descricao: str
    #: Nome da conta do portal que agiu.
    autor: str
    criado_em: datetime


class AcaoPersonalizada(BaseModel):
    """Ação ou conector do agente (custom action, conector, ação, plugin)."""

    name: str | None = None
    description: str | None = None


class Capacidades(BaseModel):
    """O que o agente usa: conhecimento, ferramentas e ações (capacidades, recursos, conectores)."""

    le_sharepoint_onedrive: bool
    qtd_itens_sharepoint: int
    usa_code_interpreter: bool
    gera_imagens: bool
    tem_arquivos: bool
    qtd_arquivos: int
    tem_custom_actions: bool
    custom_actions: list[AcaoPersonalizada]
    #: Só se há instruções; o texto delas nunca sai (IA-D3).
    tem_instrucoes: bool


class Classificacao(BaseModel):
    """Classificação do Base360 e sensibilidade (categoria, eixo de valor, recorte, rótulo)."""

    categoria: str | None
    eixo_valor: str | None
    confianca_categoria: str | None
    recorte: Recorte
    sensibilidade: str | None


class ItemFicha(BaseModel):
    """Ficha de um item com alertas e histórico (ficha, detalhe, agente, cadastro)."""

    chave_item: str
    tipo: TipoDeItem
    origem: Origem
    nome: str | None
    plataforma: str
    status: StatusDoItem
    title_id: str | None
    bot_id: str | None
    environment_id: str | None
    environment_nome: str | None
    canais: list[str]
    criado_em: datetime | None
    modificado_em: datetime | None
    fornecedor: str | None
    responsavel_email: str | None
    responsavel_origem: OrigemDoResponsavel | None
    empresa: str | None
    tem_dono: bool
    usuarios_compartilhados: int | None
    ultimo_uso: date | None
    dias_sem_uso: int | None
    usuarios_ativos: int
    total_sessoes: int
    creditos_faturados: float
    creditos_nao_faturados: float
    capacidades: Capacidades
    classificacao: Classificacao
    descricao: str | None
    marcado_desativacao: bool
    alertas: list[AlertaDoItem]
    historico: list[Evento]
    data_referencia: date | None
    #: Versão da governança do item, para responsável e desativação (IA-V6); 0 sem registro.
    versao: int


_Observacao = Annotated[str | None, Field(default=None, max_length=500)]
_Versao = Annotated[int, Field(ge=0)]


class ResponsavelEntrada(BaseModel):
    """Responsável que a governança atribui ao item (responsável, dono, atribuição, owner)."""

    email: EmailObrigatorio
    observacao: _Observacao
    versao: _Versao


class RevisaoEntrada(BaseModel):
    """Pedido de revisão ao responsável do item (revisão, pedido, solicitação, cobrança)."""

    observacao: _Observacao


class DesativacaoDoItemEntrada(BaseModel):
    """Marcação ou desmarcação do item para desativação (desativação, desligar, aposentar)."""

    marcado: bool
    observacao: _Observacao
    versao: _Versao
