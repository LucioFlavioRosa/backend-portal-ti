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

from app.banco.busca_por_palavras import trecho_literal
from app.banco.consultas_do_inventario_ia import consulta, contagem_de_itens, lista_de_itens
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
    """Lista os itens do inventário com filtros, ordem e página (lista, busca, filtro, itens).

    A página começa em 1; além da última, a lista vem vazia com o total do filtro.
    """
    pagina = consulta.pagina
    linhas = _itens(sessao, consulta, pagina=pagina, tamanho=consulta.tamanho)
    if linhas:
        total = linhas[0]["total_filtrado"]
    elif pagina > 1 and _inventario_ativo(sessao):
        total = sessao.execute(contagem_de_itens(), _parametros(consulta)).scalar_one()
    else:
        total = 0
    itens = [ItemResumo(**linha) for linha in linhas]
    return PaginaItens(itens=itens, total=total, pagina=pagina, tamanho=consulta.tamanho)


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
    grupos: dict[str, list[OpcaoFiltro]] = {grupo: [] for grupo in (*_GRUPOS_DE_OPCOES, "alertas")}
    if not _inventario_ativo(sessao):
        return FiltrosItens(**grupos)
    for linha in sessao.execute(consulta("opcoes_de_filtro")).mappings():
        grupos[linha["grupo"]].append(OpcaoFiltro(valor=linha["valor"], total=linha["total"]))
    grupos["alertas"] = [
        OpcaoFiltro(valor=alerta.codigo, rotulo=alerta.nome, total=alerta.total)
        for alerta in alertas(sessao)
    ]
    return FiltrosItens(**grupos)


def alertas(sessao: Session) -> list[AlertaResumo]:
    """Lista as oito regras de alerta com o total de itens (alertas, regras, severidade)."""
    totais: dict[str, Any] = {}
    if _inventario_ativo(sessao):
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
    if _inventario_ativo(sessao):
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


def _inventario_ativo(sessao: Session) -> bool:
    """Diz se há inventário ativo e, havendo, passa os limites à visão (ativo, limites)."""
    if INVENTARIO not in tipos_ativos(sessao):
        return False
    aplicar_limites(sessao)
    return True


def _parametros(filtro: FiltroDaLista) -> dict[str, Any]:
    parametros: dict[str, Any] = filtro.model_dump(include=set(FILTROS_DA_LISTA))
    parametros["origem"] = regra.origens(filtro.origem)
    parametros["q"] = trecho_literal(filtro.q) if filtro.q else None
    return parametros


def _itens(
    sessao: Session, filtro: FiltroDaLista, *, pagina: int | None = None, tamanho: int = 10
) -> list[dict]:
    parametros = _parametros(filtro)
    if not _inventario_ativo(sessao):
        return []
    if pagina is not None:
        parametros.update(limite=tamanho, deslocamento=(pagina - 1) * tamanho)
    crescente = regra.direcao_crescente(filtro.ordenar, filtro.direcao)
    sql = lista_de_itens(filtro.ordenar, crescente, paginada=pagina is not None)
    return [dict(linha) for linha in sessao.execute(sql, parametros).mappings()]
