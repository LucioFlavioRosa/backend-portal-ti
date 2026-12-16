"""Regras da organização que não dependem de banco."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

from app.dominio.erros import RegraViolada


def codigo_do_nome(nome: str) -> str:
    """O id de torre e de N2: legível, estável e sem acento. Não muda ao renomear."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFD", nome) if unicodedata.category(c) != "Mn"
    )
    codigo = re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")
    if not codigo:
        raise RegraViolada("O nome precisa ter ao menos uma letra ou um número.")
    return codigo


def codigo_livre(base: str, usados: set[str]) -> str:
    """Escolhe o primeiro código livre: a base ou ela com `-2`, `-3`... (id, slug, sufixo).

    Args:
        usados: os códigos já gravados que começam pela base.
    """
    codigo, numero = base, 1
    while codigo in usados:
        numero += 1
        codigo = f"{base}-{numero}"
    return codigo


_LIGADOS = {
    "sistemas": ("sistema", "sistemas"),
    "n2": ("N2", "N2"),
    "lideres": ("líder", "líderes"),
    "acessos": ("acesso concedido", "acessos concedidos"),
}


def o_que_impede_remover(
    quem: str, rotulos: Mapping[str, tuple[str, str]] | None = None, **ligados: int
) -> str | None:
    """Só caixa vazia se remove. Sistema desativado também conta: ele segue ligado a ela.

    Args:
        rotulos: singular e plural de cada chave de `ligados`; sem ele, os da Organização.
    """
    rotulos = rotulos or _LIGADOS
    partes = [f"{n} {rotulos[chave][n != 1]}" for chave, n in ligados.items() if n]
    if not partes:
        return None
    lista = partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]
    return f"{quem} tem {lista}. Mova ou remova o que está ligado antes de apagar."
