"""O nome de uma pessoa que parece juntar várias (aviso de vários nomes, C.3)."""

from __future__ import annotations

import re

#: Vírgula, ponto e vírgula e barra separam nomes; "e" também, entre duas palavras.
_SEPARADOR = re.compile(r"[,;/]")
_E_ENTRE_NOMES = re.compile(r"\w\s+e\s+\w", re.IGNORECASE)


def parece_varias_pessoas(nome: str | None) -> bool:
    """Diz se o nome parece de mais de uma pessoa (vários nomes, equipe, lista, aviso).

    O aviso não bloqueia nada: "Silva e Souza Ltda" também dispara, e isso é aceito.

    Returns:
        True quando o nome tem vírgula, ponto e vírgula ou barra entre dois trechos com
        texto, ou " e " ligando duas palavras.
    """
    if not nome:
        return False
    trechos = [t for t in _SEPARADOR.split(nome) if t.strip()]
    return len(trechos) > 1 or bool(_E_ENTRE_NOMES.search(nome))
