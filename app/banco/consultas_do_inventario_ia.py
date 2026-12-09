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
