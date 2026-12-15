"""Inventário de Agentes de IA: painel e temas (`le_inventario`) e importações da página Arquivos
(só `importa_agentes_ia`).

Não há rota que baixe o original (IA-D15): o export do inventário traz as instruções dos
agentes, que nunca saem pela API (IA-D3).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import Field
from sqlalchemy.orm import Session

from app.api.dependencias import exigir_bandeira
from app.api.parametros import Pagina
from app.armazenamento import blob
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import governar_inventario_ia as governar
from app.casos_de_uso import importar_inventario_ia as importar
from app.casos_de_uso import itens_inventario_ia as itens
from app.casos_de_uso import painel_inventario_ia as painel
from app.configuracao import obter_configuracao
from app.dominio.identidade import UsuarioAtual
from app.esquemas.inventario_ia import (
    Estado,
    Importacao,
    PaginaDeImportacoes,
    TipoDeArquivo,
    TipoDeArquivoSaida,
)
from app.esquemas.itens_inventario_ia import (
    AlertaResumo,
    ConsultaDaLista,
    DesativacaoDoItemEntrada,
    FiltroDaLista,
    FiltrosItens,
    ItemFicha,
    PaginaItens,
    ResponsavelEntrada,
    RevisaoEntrada,
)
from app.esquemas.painel_inventario_ia import (
    ConsumoDetalhe,
    Painel,
    Tema,
    TemaAdocao,
    TemaClassificacao,
    TemaConsumo,
    TemaOrigem,
    TipoDeDetalhe,
)

rotas = APIRouter(prefix="/api/inventario-ia", tags=["inventário de agentes de IA"])

QuemImporta = Annotated[UsuarioAtual, Depends(exigir_bandeira("importa_agentes_ia"))]
QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemGoverna = Annotated[UsuarioAtual, Depends(exigir_bandeira("governa_agentes_ia"))]
#: Horário de Brasília, sem horário de verão: dá a data do nome da exportação.
BRASILIA = timezone(timedelta(hours=-3))
#: Uma das quatro páginas de tema, discriminada pelo campo `tema` (contrato).
PaginaDeTema = Annotated[
    TemaOrigem | TemaClassificacao | TemaAdocao | TemaConsumo, Field(discriminator="tema")
]


def _sem_armazenamento(erro: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(erro))


@rotas.get("/painel/temas/{tema}")
def ler_tema(sessao: SessaoDoPedido, _usuario: QuemLe, tema: Tema) -> PaginaDeTema:
    """Lê uma página de tema: origem, classificação, adoção ou consumo (tema, aprofundamento)."""
    return painel.tema(sessao, tema)


@rotas.get("/consumo/detalhe")
def ler_detalhe_de_consumo(
    sessao: SessaoDoPedido, _usuario: QuemLe, tipo: TipoDeDetalhe, valor: str
) -> ConsumoDetalhe:
    """Lê o detalhe do consumo de um dia, modelo ou recurso (créditos, drill-down, ranking)."""
    return painel.detalhe_de_consumo(sessao, tipo, valor)


@rotas.get("/itens")
def listar_itens(
    sessao: SessaoDoPedido, _usuario: QuemLe, consulta: Annotated[ConsultaDaLista, Query()]
) -> PaginaItens:
    """Lista os itens com filtros, ordem e página (lista, inventário, busca, agentes, fluxos)."""
    return itens.listar(sessao, consulta)


@rotas.get("/itens/exportacao")
def exportar_itens(
    sessao: SessaoDoPedido, _usuario: QuemLe, filtro: Annotated[FiltroDaLista, Query()]
) -> Response:
    """Exporta em CSV os itens do filtro atual (exportação, planilha, download, CSV)."""
    conteudo = itens.exportar(sessao, filtro)
    nome = f"inventario-agentes-ia-{datetime.now(BRASILIA).date().isoformat()}.csv"
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


def _rota_de_leitura(leitura: Callable[[Session], Any]) -> Callable[..., Any]:
    """Monta a rota de uma leitura sem parâmetro para quem lê (painel, opções, alertas)."""

    def rota(sessao: SessaoDoPedido, _usuario: QuemLe) -> Any:  # noqa: ANN401
        return leitura(sessao)

    return rota


#: Nome da rota -> caminho, leitura, modelo da resposta e resumo. Antes de `/itens/{chave}`.
_LEITURAS = {
    "ler_painel": ("/painel", painel.painel, Painel, "Visão geral: indicadores e gráficos."),
    "ler_opcoes_de_filtro": ("/itens/filtros", itens.opcoes, FiltrosItens, "Opções da lista."),
    "listar_alertas": ("/alertas", itens.alertas, list[AlertaResumo], "Alertas com o total."),
}
for _nome, (_caminho, _leitura, _modelo, _resumo) in _LEITURAS.items():
    rotas.add_api_route(
        _caminho,
        _rota_de_leitura(_leitura),
        methods=["GET"],
        name=_nome,
        summary=_resumo,
        response_model=_modelo,
    )


@rotas.get("/itens/{chave}")
def ler_ficha(sessao: SessaoDoPedido, _usuario: QuemLe, chave: str) -> ItemFicha:
    """Lê a ficha de um item com alertas e histórico (ficha, detalhe, agente, governança)."""
    return itens.ficha(sessao, chave)


@rotas.post("/itens/{chave}/revisoes", status_code=status.HTTP_201_CREATED)
def pedir_revisao(
    sessao: SessaoDoPedido, usuario: QuemGoverna, chave: str, dados: RevisaoEntrada | None = None
) -> ItemFicha:
    """Registra um pedido de revisão ao responsável (revisão, pedido, cobrança, governança)."""
    return governar.pedir_revisao(sessao, chave, dados or RevisaoEntrada(), usuario)


def _rota_de_governanca(acao: Callable[..., ItemFicha], entrada: type) -> Callable[..., ItemFicha]:
    """Monta a rota de uma ação de governança com versão (responsável, desativação)."""

    def rota(sessao: SessaoDoPedido, usuario: QuemGoverna, chave: str, dados: Any) -> ItemFicha:  # noqa: ANN401
        return acao(sessao, chave, dados, usuario)

    # O corpo de cada ação tem o seu modelo; o FastAPI lê o tipo daqui.
    rota.__annotations__ = {**rota.__annotations__, "dados": entrada}
    return rota


#: Caminho -> a ação, o modelo do corpo e o resumo. Respondem a ficha depois da ação.
_GOVERNANCA = {
    "responsavel": (governar.definir_responsavel, ResponsavelEntrada, "Atribui o responsável."),
    "desativacao": (
        governar.marcar_desativacao,
        DesativacaoDoItemEntrada,
        "Marca ou desfaz a desativação.",
    ),
}
for _caminho, (_acao, _entrada, _resumo) in _GOVERNANCA.items():
    rotas.add_api_route(
        f"/itens/{{chave}}/{_caminho}",
        _rota_de_governanca(_acao, _entrada),
        methods=["PUT"],
        name=f"governanca_{_caminho}",
        summary=_resumo,
        response_model=ItemFicha,
    )


@rotas.get("/importacoes/tipos")
def listar_tipos(sessao: SessaoDoPedido, _usuario: QuemImporta) -> list[TipoDeArquivoSaida]:
    """Lista os nove tipos de arquivo com situação e ativa (fontes, exports, página Arquivos)."""
    return importar.tipos(sessao)


@rotas.post("/importacoes", status_code=status.HTTP_201_CREATED)
def enviar(
    sessao: SessaoDoPedido,
    usuario: QuemImporta,
    arquivo: Annotated[UploadFile, File()],
    data_referencia: Annotated[date | None, Form()] = None,
    tipo_arquivo: Annotated[TipoDeArquivo | None, Form()] = None,
) -> Importacao:
    """Envia um export e importa na própria requisição (envio, importação, arquivo, relatório)."""
    # Um byte além do teto basta para a regra recusar sem ler um arquivo gigante.
    conteudo = arquivo.file.read(obter_configuracao().inventario_ia_tamanho_maximo + 1)
    enviado = importar.ArquivoEnviado(arquivo.filename, conteudo, data_referencia, tipo_arquivo)
    try:
        return importar.enviar(sessao, enviado, usuario)
    except blob.ArmazenamentoDesligado as erro:
        raise _sem_armazenamento(erro) from erro


@rotas.get("/importacoes")
def listar(
    sessao: SessaoDoPedido,
    _usuario: QuemImporta,
    tipo_arquivo: TipoDeArquivo | None = None,
    status_da_importacao: Annotated[Estado | None, Query(alias="status")] = None,
    pagina: Pagina = 1,
    tamanho: Annotated[int, Query(ge=1, le=100)] = 10,
) -> PaginaDeImportacoes:
    """Lista o histórico de importações por tipo e estado (histórico, envios, antigas, filtro)."""
    return importar.listar(
        sessao, tipo=tipo_arquivo, estado=status_da_importacao, pagina=pagina, tamanho=tamanho
    )


@rotas.get("/importacoes/{iid}")
def ler(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID) -> Importacao:
    """Lê uma importação: estado, contagens, avisos e erros (ficha, detalhe, resultado do envio)."""
    return importar.ler(sessao, iid)


def _rota_da_acao(acao: Callable[..., Importacao]) -> Callable[..., Importacao]:
    """Monta a rota de uma ação sobre uma importação (confirmar, cancelar, reativar)."""

    def rota(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID) -> Importacao:
        try:
            return acao(sessao, iid)
        except blob.ArmazenamentoDesligado as erro:
            raise _sem_armazenamento(erro) from erro

    return rota


#: Caminho -> a ação e o que ela faz. Todas respondem a importação depois da ação.
_ACOES = {
    "confirmacao": (importar.confirmar, "Segue com uma importação que aguarda confirmação."),
    "cancelamento": (importar.cancelar, "Cancela uma importação que aguarda confirmação."),
    "ativacao": (importar.reativar, "Reativa uma importação concluída como a ativa do tipo."),
}
for _caminho, (_acao, _resumo) in _ACOES.items():
    rotas.add_api_route(
        f"/importacoes/{{iid}}/{_caminho}",
        _rota_da_acao(_acao),
        methods=["POST"],
        name=_caminho,
        summary=_resumo,
        response_model=Importacao,
    )
