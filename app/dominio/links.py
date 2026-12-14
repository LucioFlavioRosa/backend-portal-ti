"""O formato de um link guardado no ativo: o mesmo que o banco confere (0022, 0045)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

#: `^https?://[^\s]+$`, sem diferença de caixa, como os checks do banco.
LINK = re.compile(r"https?://\S+", re.IGNORECASE)
TAMANHO_DO_LINK = 2048
#: O usuário e a senha antes do endereço: até o último `@` antes do caminho.
_CREDENCIAIS = re.compile(r"^(https?://)[^/?#]*@", re.IGNORECASE)


def e_link_http(link: str) -> bool:
    """Diz se o texto é um link http ou https que o banco aceita (URL, endereço, formato).

    Args:
        link: o texto já aparado.
    Returns:
        True se começa por http:// ou https://, tem endereço, não tem espaço e cabe em 2048
        caracteres.
    """
    if not LINK.fullmatch(link) or len(link) > TAMANHO_DO_LINK:
        return False
    try:
        return bool(urlsplit(link).hostname)
    except ValueError:
        return False


def link_com_credenciais(link: str) -> bool:
    """Diz se o link traz usuário ou senha embutidos (`https://user:pass@host`, credencial).

    Returns:
        True também para o link que não se consegue ler: na dúvida, é suspeito.
    """
    try:
        partes = urlsplit(link)
    except ValueError:
        return True
    return partes.username is not None or partes.password is not None


def sem_credenciais(link: str | None) -> str | None:
    """Tira usuário e senha embutidos do link antes de mostrá-lo (credencial, senha, userinfo).

    Vale também para o link que não se consegue ler: o corte é pelo texto, não pela leitura.
    Texto que não começa por http(s):// passa igual.

    Args:
        link: o texto gravado; nulo ou vazio volta como veio.
    """
    return _CREDENCIAIS.sub(r"\1", link) if link else link
