"""Busca de nome por palavras: todas precisam aparecer, em qualquer ordem, sem acento nem caixa.

O banco compara com o mesmo mapa (`banco/busca_por_palavras`): a infra não libera `unaccent`,
e as duas pontas só concordam se tirarem o acento do mesmo jeito. Letra fora do mapa
(ex.: ß, æ) fica como está nas duas.
"""

from __future__ import annotations

import unicodedata

# "İ" e "ı" (turco): o `lower` do Python faz de "İ" um "i" com ponto combinante, e o do
# banco, só "i". Mapeados antes do `lower`, os dois dão "i".
COM_ACENTO = "ÁÀÂÃÄÅÉÈÊËÍÌÎÏİÓÒÔÕÖØÚÙÛÜÝÇÑáàâãäåéèêëíìîïıóòôõöøúùûüýÿçñ"
SEM_ACENTO = "AAAAAAEEEEIIIIIOOOOOOUUUUYCNaaaaaaeeeeiiiiioooooouuuuyycn"
_MAPA = str.maketrans(COM_ACENTO, SEM_ACENTO)


def sem_acento(texto: str) -> str:
    """Composto (NFC) antes do mapa: "c" + cedilha combinante vira "ç" e depois "c"."""
    return unicodedata.normalize("NFC", texto).translate(_MAPA).lower()


def palavras(q: str | None) -> list[str]:
    """Todas contam: a rota já limita o tamanho do texto. "Pessoa Grupo 1" → pessoa, grupo, 1."""
    return sem_acento(q or "").split()


#: P85 (provisório): a busca do inventário (`/api/ativos?q=` e `/api/busca`) casa o texto
#: inteiro, na ordem digitada; a de pessoas casa cada palavra em qualquer ordem.
BUSCA_DO_INVENTARIO_EM_QUALQUER_ORDEM = False


def contem_o_termo(texto: str, termo: str) -> bool:
    """Diz se o texto contém o que se buscou (busca do inventário, filtro, pesquisa).

    Args:
        texto: o texto já normalizado (sem acento, minúsculo).
        termo: a busca, normalizada do mesmo jeito.
    """
    if BUSCA_DO_INVENTARIO_EM_QUALQUER_ORDEM:
        return all(p in texto for p in termo.split())
    return termo in texto
