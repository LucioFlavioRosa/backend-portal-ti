"""Inventário de Agentes de IA (IA-5): lista, opções de filtro, exportação, ficha e alertas.

Tudo sai da visão `ia_item` com as importações ativas. Sem o inventário ativo, a lista vem
vazia, como o painel (07, "Sem inventário carregado"), e a ficha não existe (IA-P30).
"""

from __future__ import annotations

import csv
import io
from dataclasses import asdict
from typing import Any

from sqlalchemy.orm import Session

from app.banco.consultas_do_inventario_ia import consulta, lista_de_itens
from app.casos_de_uso.painel_inventario_ia import INVENTARIO, aplicar_limites, tipos_ativos
from app.configuracao import obter_configuracao
from app.dominio import itens_do_inventario_ia as regra
from app.dominio.erros import NaoEncontrado
from app.esquemas.itens_inventario_ia import (
    FILTROS_DA_LISTA,
    AlertaDoItem,
    AlertaResumo,
    Capacidades,
    Classificacao,
    ConsultaDaLista,
    Evento,
    FiltroDaLista,
    FiltrosItens,
    ItemFicha,
    OpcaoFiltro,
    PaginaItens,
)
from app.esquemas.painel_inventario_ia import ItemResumo

_GRUPOS_DE_OPCOES = ("tipos", "plataformas", "status", "empresas", "categorias")
_CAPACIDADES = tuple(Capacidades.model_fields)
_CLASSIFICACAO = tuple(Classificacao.model_fields)


def listar(sessao: Session, consulta: ConsultaDaLista) -> PaginaItens:
    """Lista os itens do inventário com filtros, ordem e página (lista, busca, filtro, itens)."""
    linhas = _itens(sessao, consulta, pagina=consulta.pagina, tamanho=consulta.tamanho)
    total = linhas[0]["total_filtrado"] if linhas else 0
    itens = [ItemResumo(**linha) for linha in linhas]
    return PaginaItens(itens=itens, total=total, pagina=consulta.pagina, tamanho=consulta.tamanho)


def exportar(sessao: Session, filtro: FiltroDaLista) -> bytes:
    """Exporta em CSV os itens do filtro atual, sem página (exportação, planilha, CSV, download).

    Returns:
        CSV com `;`, UTF-8 com BOM; a empresa no lugar do e-mail (IA-V7) e fórmula como texto.
    """
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(regra.COLUNAS_DA_EXPORTACAO)
    for linha in _itens(sessao, filtro):
        escritor.writerow(
            [regra.celula_de_planilha(linha[c]) for c in regra.COLUNAS_DA_EXPORTACAO.values()]
        )
    return saida.getvalue().encode("utf-8-sig")


def opcoes(sessao: Session) -> FiltrosItens:
    """Lista as opções das caixas de seleção com o total de cada (filtros, opções, facetas)."""
    grupos: dict[str, list[OpcaoFiltro]] = {grupo: [] for grupo in _GRUPOS_DE_OPCOES}
    if INVENTARIO in tipos_ativos(sessao):
        aplicar_limites(sessao)
        for linha in sessao.execute(consulta("opcoes_de_filtro")).mappings():
            grupos[linha["grupo"]].append(OpcaoFiltro(valor=linha["valor"], total=linha["total"]))
    em_alerta = [
        OpcaoFiltro(valor=alerta.codigo, rotulo=alerta.nome, total=alerta.total)
        for alerta in alertas(sessao)
    ]
    return FiltrosItens(**grupos, alertas=em_alerta)


def alertas(sessao: Session) -> list[AlertaResumo]:
    """Lista as oito regras de alerta com o total de itens (alertas, regras, severidade)."""
    totais: dict[str, Any] = {}
    if INVENTARIO in tipos_ativos(sessao):
        aplicar_limites(sessao)
        totais = dict(sessao.execute(consulta("alertas")).mappings().one())
    return [
        AlertaResumo(**asdict(alerta), total=totais.get(alerta.codigo, 0))
        for alerta in _regras_de_alerta()
    ]


def ficha(sessao: Session, chave: str) -> ItemFicha:
    """Lê a ficha de um item com alertas e histórico (ficha, detalhe, agente, cadastro).

    Raises:
        NaoEncontrado: chave sem item, ou nenhum inventário ativo (404).
    """
    linha = None
    if INVENTARIO in tipos_ativos(sessao):
        aplicar_limites(sessao)
        linha = sessao.execute(consulta("ficha"), {"chave": chave}).mappings().one_or_none()
    if linha is None:
        raise NaoEncontrado("Item não encontrado.")
    campos = dict(linha)
    em_alerta = [
        AlertaDoItem(**asdict(alerta))
        for alerta in _regras_de_alerta()
        if campos.pop(f"al_{alerta.codigo}", False)
    ]
    capacidades = Capacidades(**{nome: campos.pop(nome) for nome in _CAPACIDADES})
    classificacao = Classificacao(**{nome: campos.pop(nome) for nome in _CLASSIFICACAO})
    historico = [
        Evento(**evento)
        for evento in sessao.execute(consulta("historico_do_item"), {"chave": chave}).mappings()
    ]
    return ItemFicha(
        **campos,
        capacidades=capacidades,
        classificacao=classificacao,
        alertas=em_alerta,
        historico=historico,
    )


def _regras_de_alerta() -> list[regra.Alerta]:
    configuracao = obter_configuracao()
    return regra.alertas(
        configuracao.inventario_ia_consumo_alto, configuracao.inventario_ia_dias_parado
    )


def _itens(
    sessao: Session, filtro: FiltroDaLista, *, pagina: int | None = None, tamanho: int = 10
) -> list[dict]:
    parametros: dict[str, Any] = filtro.model_dump(include=set(FILTROS_DA_LISTA))
    parametros["origem"] = regra.origens(filtro.origem)
    if INVENTARIO not in tipos_ativos(sessao):
        return []
    aplicar_limites(sessao)
    if pagina is not None:
        parametros.update(limite=tamanho, deslocamento=(pagina - 1) * tamanho)
    crescente = regra.direcao_crescente(filtro.ordenar, filtro.direcao)
    sql = lista_de_itens(filtro.ordenar, crescente, paginada=pagina is not None)
    return [dict(linha) for linha in sessao.execute(sql, parametros).mappings()]
