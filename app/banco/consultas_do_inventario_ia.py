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


def sql_de(nome: str) -> str:
    """Devolve o texto de um bloco, para compor com ordem e limite (SQL bruto, fragmento)."""
    return _blocos()[nome]
