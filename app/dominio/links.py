"""O formato de um link guardado no ativo: o mesmo que o banco confere (0022, 0045)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

#: `^https?://[^\s]+$`, sem diferença de caixa, como os checks do banco.
LINK = re.compile(r"https?://\S+", re.IGNORECASE)
TAMANHO_DO_LINK = 2048


def e_link_http(link: str) -> bool:
    """Diz se o texto é um link http ou https que o banco aceita (URL, endereço, formato).

    Args:
        link: o texto já aparado.
    Returns:
        True se começa por http:// ou https://, não tem espaço e cabe em 2048 caracteres.
    """
    return bool(LINK.fullmatch(link)) and len(link) <= TAMANHO_DO_LINK


def link_com_credenciais(link: str) -> bool:
    """Diz se o link traz usuário ou senha embutidos (`https://user:pass@host`, credencial)."""
    try:
        partes = urlsplit(link)
    except ValueError:
        return False
    return partes.username is not None or partes.password is not None
