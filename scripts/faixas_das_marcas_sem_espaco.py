"""Gera as faixas das marcas sem espaço (`Mn`) para a regex de `mapa_nome_normalizado`.

O Postgres não tem `\\p{Mn}` na regex: a migration lista as faixas por escrito, uma constante
SQL por linha (constantes vizinhas separadas por quebra de linha se juntam). Rode com o Python
da imagem de produção, que é o `unicodedata` que `nome_do_ativo.nome_normalizado` usa:

    python scripts/faixas_das_marcas_sem_espaco.py

e cole a saída dentro do `[...]` da migration.
"""

from __future__ import annotations

import sys
import unicodedata

LARGURA = 96


def faixas_das_marcas() -> list[tuple[int, int]]:
    """Agrupa os pontos de categoria `Mn` em faixas contínuas (marca, acento, diacrítico).

    Returns:
        Pares (primeiro, último), em ordem, dos pontos do Unicode deste Python.
    """
    faixas: list[tuple[int, int]] = []
    for ponto in range(sys.maxunicode + 1):
        if unicodedata.category(chr(ponto)) != "Mn":
            continue
        if faixas and faixas[-1][1] == ponto - 1:
            faixas[-1] = (faixas[-1][0], ponto)
        else:
            faixas.append((ponto, ponto))
    return faixas


def _escape(ponto: int) -> str:
    return f"\\u{ponto:04x}" if ponto <= 0xFFFF else f"\\U{ponto:08x}"


def constantes_sql(faixas: list[tuple[int, int]]) -> list[str]:
    """Escreve as faixas como constantes SQL da regex (escape, classe, colchetes, migration).

    Cada ponto sai como escape `\\uXXXX` ou, fora do plano básico, `\\UXXXXXXXX`.

    Args:
        faixas: pares (primeiro, último), os dois inclusos; um par de pontos iguais é um ponto só.
    Returns:
        Uma constante `'...'` por linha, de até `LARGURA` caracteres.
    """
    pedacos = [_escape(a) if a == b else f"{_escape(a)}-{_escape(b)}" for a, b in faixas]
    linhas, atual = [], ""
    for pedaco in pedacos:
        if len(atual) + len(pedaco) > LARGURA - 2:
            linhas.append(f"'{atual}'")
            atual = ""
        atual += pedaco
    linhas.append(f"'{atual}'")
    return linhas


if __name__ == "__main__":
    print(f"-- Unicode {unicodedata.unidata_version}, Python {sys.version.split()[0]}")
    print("\n".join(constantes_sql(faixas_das_marcas())))
