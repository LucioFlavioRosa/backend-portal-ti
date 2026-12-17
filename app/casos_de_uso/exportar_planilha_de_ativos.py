"""Baixar o inventário como planilha (.xlsx), para todos que leem os ativos."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.banco.sessao import ler_num_instante
from app.casos_de_uso import arquivo_xlsx_de_ativos
from app.casos_de_uso.ler_ficha import papel_de
from app.casos_de_uso.planilha_de_ativos import (
    ativos_da_planilha,
    carregar_listas,
    colunas_das_perguntas_do_papel,
)
from app.dominio.identidade import UsuarioAtual


def exportar(sessao: Session, usuario: UsuarioAtual) -> bytes:
    """Gera a planilha .xlsx com todos os ativos e as listas de valores (download, inventário).

    As perguntas da ficha entram como colunas só se o papel de quem baixa as lê na ficha: a
    restrita a outro papel não aparece. Tudo, a aba Listas inclusive, sai do mesmo instante
    do banco: o nome da função e a versão do ativo nunca vêm de antes e depois de uma
    reorganização do Mapa de funções. O arquivo se monta depois que a leitura devolve a
    conexão.

    Returns:
        O conteúdo do arquivo: aba Ativos, aba Listas e aba Como preencher.
    """

    def ler(s: Session) -> tuple:
        perguntas, _ = colunas_das_perguntas_do_papel(s, papel_de(usuario))
        return ativos_da_planilha(s, perguntas), carregar_listas(s), perguntas

    return arquivo_xlsx_de_ativos.gerar(*ler_num_instante(sessao, ler))
