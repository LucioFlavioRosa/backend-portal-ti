"""As telas de leitura. Todas recebem o mesmo recorte e só pedem `le_inventario`.

A permissão roda antes: a tela guardada é a mesma para todo mundo que lê.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic_core import to_json
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.banco.tabelas_vocabulario import Funcao, SituacaoAtivo
from app.casos_de_uso import base_do_inventario, ler_telas
from app.casos_de_uso.cache_de_leituras import CacheDeLeituras, Fotografia, cache_para
from app.configuracao import Configuracao, obter_configuracao
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import (
    BASE_PADRAO,
    TODAS_AS_SITUACOES,
    TODAS_AS_TORRES,
    AtivoNaBase,
    EstruturaDaBase,
    Recorte,
)
from app.esquemas.leituras import (
    AvaliacaoSaida,
    BuscaSaida,
    CapabilitiesSaida,
    InicioSaida,
    MinhasFichasSaida,
    OndeRodaSaida,
    PadroesSaida,
    PlataformasSaida,
    RiscoSaida,
    TechForBusinessSaida,
)

rotas = APIRouter(prefix="/api", tags=["leituras"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]


def obter_cache(
    configuracao: Annotated[Configuracao, Depends(obter_configuracao)],
) -> CacheDeLeituras:
    return cache_para(configuracao.leituras_cache_segundos, configuracao.leituras_piso_segundos)


CacheDoPedido = Annotated[CacheDeLeituras, Depends(obter_cache)]


def conferir_situacao(sessao: Session, situacao: str) -> None:
    if situacao in (BASE_PADRAO, TODAS_AS_SITUACOES):
        return
    if sessao.get(SituacaoAtivo, situacao) is None:
        raise RegraViolada("Escolha um status da lista.")


def obter_recorte(torre: str = TODAS_AS_TORRES, situacao: str = BASE_PADRAO) -> Recorte:
    return Recorte(torre=torre, situacao=situacao)


RecorteDoPedido = Annotated[Recorte, Depends(obter_recorte)]


def _fotografia(sessao: Session, cache: CacheDeLeituras) -> Fotografia:
    """Nunca segura conexão enquanto espera uma trava do cache.

    Quem tem a trava pode estar esperando uma conexão: com o pool cheio de quem espera a trava,
    a API para com a CPU em zero até o tempo limite do pool. O commit devolve a conexão.

    A estrutura é lida antes do commit: a estrutura nova força outra fotografia (CA-407).
    """

    def ler_estrutura_e_soltar() -> EstruturaDaBase:
        estrutura = base_do_inventario.ler_estrutura(sessao)
        sessao.commit()
        return estrutura

    sessao.commit()
    return cache.fotografia(
        lambda: base_do_inventario.carregar_consistente(sessao), ler_estrutura_e_soltar
    )


def base_guardada(sessao: Session, cache: CacheDeLeituras) -> Sequence[AtivoNaBase]:
    return _fotografia(sessao, cache).base


def tela(
    sessao: Session,
    cache: CacheDeLeituras,
    recorte: Recorte,
    chave: Hashable,
    montar: Callable[[Sequence[AtivoNaBase]], object],
) -> Response:
    """Guarda o JSON pronto: serializar a lista inteira também pesa."""
    foto = _fotografia(sessao, cache)

    def montada() -> bytes:
        conferir_situacao(sessao, recorte.situacao)
        conteudo = to_json(montar(foto.base))
        sessao.commit()
        return conteudo

    conteudo = foto.tela((chave, recorte), montada)
    return Response(content=conteudo, media_type="application/json")


@rotas.get("/inicio", response_model=InicioSaida)
def inicio(
    sessao: SessaoDoPedido, usuario: QuemLe, recorte: RecorteDoPedido, cache: CacheDoPedido
) -> Response:
    """Mostra o painel de pendências: a base inteira ao superusuário, a carteira ao Owner."""
    owner = ler_telas.owner_do_painel(sessao, usuario)
    if owner is None:
        return tela(
            sessao, cache, recorte, "inicio", lambda base: ler_telas.inicio(sessao, base, recorte)
        )
    # O painel do Owner é por pessoa: fica fora do cache das telas, que é de todos.
    conferir_situacao(sessao, recorte.situacao)
    painel = ler_telas.inicio(sessao, base_guardada(sessao, cache), recorte, owner)
    return Response(content=to_json(painel), media_type="application/json")


@rotas.get("/inicio/minhas-fichas")
def minhas_fichas(
    sessao: SessaoDoPedido, usuario: QuemLe, cache: CacheDoPedido
) -> MinhasFichasSaida:
    """Por pessoa e fora do cache das telas: cada um vê só a própria lista (PR 7)."""
    ler_telas.owner_do_painel(sessao, usuario)
    return ler_telas.minhas_fichas(sessao, base_guardada(sessao, cache), usuario)


@rotas.get("/capabilities", response_model=CapabilitiesSaida)
def capabilities(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    recorte: RecorteDoPedido,
    cache: CacheDoPedido,
    impacto: UUID | None = None,
) -> Response:
    return tela(
        sessao,
        cache,
        recorte,
        ("capabilities", impacto),
        lambda base: ler_telas.capabilities(sessao, base, recorte, impacto),
    )


@rotas.get("/tech-for-business", response_model=TechForBusinessSaida)
def tech_for_business(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    recorte: RecorteDoPedido,
    cache: CacheDoPedido,
    agrupar: Literal["org", "resp", "natureza", "gestao", "status", "torre"] = "org",
) -> Response:
    return tela(
        sessao,
        cache,
        recorte,
        ("negocio", agrupar),
        lambda base: ler_telas.tech_for_business(sessao, base, recorte, agrupar),
    )


@rotas.get("/tech-for-tech/onde-roda", response_model=OndeRodaSaida)
def onde_roda(
    sessao: SessaoDoPedido, _usuario: QuemLe, recorte: RecorteDoPedido, cache: CacheDoPedido
) -> Response:
    return tela(
        sessao, cache, recorte, "onde-roda", lambda base: ler_telas.onde_roda(sessao, base, recorte)
    )


@rotas.get("/tech-for-tech/risco", response_model=RiscoSaida)
def risco(
    sessao: SessaoDoPedido, _usuario: QuemLe, recorte: RecorteDoPedido, cache: CacheDoPedido
) -> Response:
    return tela(sessao, cache, recorte, "risco", lambda base: ler_telas.risco(base, recorte))


@rotas.get("/tech-for-tech/plataformas", response_model=PlataformasSaida)
def plataformas(
    sessao: SessaoDoPedido, _usuario: QuemLe, recorte: RecorteDoPedido, cache: CacheDoPedido
) -> Response:
    return tela(
        sessao,
        cache,
        recorte,
        "plataformas",
        lambda base: ler_telas.tech_plataformas(base, recorte),
    )


@rotas.get("/tech-for-tech/padroes", response_model=PadroesSaida)
def padroes(
    sessao: SessaoDoPedido, _usuario: QuemLe, recorte: RecorteDoPedido, cache: CacheDoPedido
) -> Response:
    return tela(
        sessao, cache, recorte, "padroes", lambda base: ler_telas.padroes(sessao, base, recorte)
    )


@rotas.get("/avaliacao", response_model=AvaliacaoSaida)
def avaliacao(
    sessao: SessaoDoPedido, _usuario: QuemLe, recorte: RecorteDoPedido, cache: CacheDoPedido
) -> Response:
    return tela(
        sessao, cache, recorte, "avaliacao", lambda base: ler_telas.avaliacao(base, recorte)
    )


@rotas.get("/busca")
def busca(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    cache: CacheDoPedido,
    q: Annotated[str, Query(max_length=100)] = "",
    limite: Annotated[int | None, Query(ge=1, le=500)] = None,
    torre: str = TODAS_AS_TORRES,
    # Quem procura pelo nome precisa achar também o descontinuado.
    situacao: str = TODAS_AS_SITUACOES,
) -> BuscaSaida:
    """O texto digitado não vira chave: expulsaria as telas. A base por baixo é a guardada."""
    conferir_situacao(sessao, situacao)
    base = base_guardada(sessao, cache)
    nomes = {f.id: f.nome for f in sessao.scalars(select(Funcao))}
    return ler_telas.busca(base, Recorte(torre=torre, situacao=situacao), q, limite, nomes)
