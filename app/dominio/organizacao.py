"""Regras da organização que não dependem de banco."""

from __future__ import annotations

import re
import unicodedata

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
