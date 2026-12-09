"""Consultas do painel do Inventário de Agentes de IA, lidas de `consultas_do_inventario_ia.sql`."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from sqlalchemy import TextClause, text

_ARQUIVO = Path(__file__).with_suffix(".sql")
_INICIO_DO_BLOCO = re.compile(r"^-- @(\w+).*$", re.M)


@cache
def _blocos() -> dict[str, str]:
    conteudo = _ARQUIVO.read_text(encoding="utf-8")
    partes = _INICIO_DO_BLOCO.split(conteudo)
    pares = zip(partes[1::2], partes[2::2], strict=True)
    return {nome: sql.strip().rstrip(";") for nome, sql in pares}


def consulta(nome: str) -> TextClause:
    """Devolve o SQL de um bloco `-- @nome` do arquivo (consulta, indicador, gráfico, painel).

    Args:
        nome: o nome depois de `-- @`, como `kpis_inventario` ou `plataformas`.
    Raises:
        KeyError: bloco que o arquivo não tem.
    """
    return text(_blocos()[nome])


#: Colunas de `ia_item` que ordenam um destaque; nenhuma outra entra no SQL.
COLUNAS_DE_DESTAQUE = frozenset({"criado_em", "total_sessoes"})


def destaque(coluna: str) -> TextClause:
    """Monta a consulta dos itens com maior valor numa coluna (destaque, ranking, top, recentes).

    Args:
        coluna: uma de `COLUNAS_DE_DESTAQUE`; itens sem valor ficam de fora.
    Returns:
        A consulta, com o parâmetro `:limite`.
    Raises:
        ValueError: coluna fora de `COLUNAS_DE_DESTAQUE`.
    """
    if coluna not in COLUNAS_DE_DESTAQUE:
        raise ValueError(f"coluna de destaque desconhecida: {coluna}")
    return text(
        f"select * from ({_blocos()['item_resumo']}) item where {coluna} is not null "
        f"order by {coluna} desc, chave_item limit :limite"
    )


#: Colunas pelas quais a lista de itens ordena (contrato `Ordenar`); nenhuma outra entra no SQL.
COLUNAS_DE_ORDEM = frozenset(
    {"total_sessoes", "nome", "ultimo_uso", "usuarios_ativos", "creditos_faturados"}
)


def lista_de_itens(ordenar: str, crescente: bool, *, paginada: bool) -> TextClause:
    """Monta a consulta da lista de itens com filtros e ordem (lista, busca, exportação, página).

    Os parâmetros são os de `@filtro_de_itens`, mais `:limite` e `:deslocamento` se paginada.
    Nulos ficam no fim nas duas direções; o nome e depois a chave desempatam. A view `ia_item`
    entra uma vez, materializada: o resumo e o filtro a leem duas vezes, e sem isso o Postgres
    pode recalculá-la a cada linha (minutos com alguns milhares de itens).

    Args:
        ordenar: uma de `COLUNAS_DE_ORDEM`.
        crescente: verdadeiro para `asc`.
    Returns:
        A consulta, com `total_filtrado` em cada linha.
    Raises:
        ValueError: coluna fora de `COLUNAS_DE_ORDEM`.
    """
    if ordenar not in COLUNAS_DE_ORDEM:
        raise ValueError(f"coluna de ordem desconhecida: {ordenar}")
    direcao = "asc" if crescente else "desc"
    pagina = " limit :limite offset :deslocamento" if paginada else ""
    return text(
        "with ia_item as materialized (select * from ia_item) "
        f"select r.*, count(*) over () as total_filtrado from ({_blocos()['item_resumo']}) r "
        f"join ia_item i on i.chave_item = r.chave_item where {_blocos()['filtro_de_itens']} "
        f"order by r.{ordenar} {direcao} nulls last, r.nome nulls last, r.chave_item{pagina}"
    )


def contagem_de_itens() -> TextClause:
    """Conta os itens do filtro, para a página além da última (total, contagem, filtro)."""
    return text(f"select count(*) from ia_item i where {_blocos()['filtro_de_itens']}")
