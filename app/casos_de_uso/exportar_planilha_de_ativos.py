"""Baixar o inventário como planilha (.xlsx), para todos que leem os ativos."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.casos_de_uso import arquivo_xlsx_de_ativos
from app.casos_de_uso.planilha_de_ativos import ativos_da_planilha, carregar_listas


def exportar(sessao: Session) -> bytes:
    """Gera a planilha .xlsx com todos os ativos e as listas de valores (download, inventário).

    Returns:
        O conteúdo do arquivo: aba Ativos, aba Listas e aba Como preencher.
    """
    return arquivo_xlsx_de_ativos.gerar(ativos_da_planilha(sessao), carregar_listas(sessao))
