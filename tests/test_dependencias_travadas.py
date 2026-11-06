"""As dependências declaradas estão nos dois locks.

O CI instala `requirements-dev.txt` e depois `pip install --no-deps -e .`, então o
que faltar no lock não chega. Não confere versão: só a presença.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _normaliza(nome: str) -> str:
    """PEP 503, sem o extra: `pyjwt[crypto]` e `PyJWT` são o mesmo pacote."""
    sem_extra = nome.split("[", 1)[0]
    return re.sub(r"[-_.]+", "-", sem_extra).lower().strip()


def _declaradas() -> set[str]:
    com = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    nomes = set()
    for bruta in com["project"]["dependencies"]:
        nome = re.split(r"[<>=!;~ ]", bruta, maxsplit=1)[0]
        if nome:
            nomes.add(_normaliza(nome))
    return nomes


def _travadas(arquivo: str) -> set[str]:
    nomes = set()
    for linha in (RAIZ / arquivo).read_text(encoding="utf-8").splitlines():
        if not linha or linha.startswith((" ", "#", "-")):
            continue
        nome = linha.split("==")[0].strip()
        if nome:
            nomes.add(_normaliza(nome))
    return nomes


def test_toda_dependencia_declarada_esta_nos_DOIS_locks():
    declaradas = _declaradas()
    assert declaradas

    for arquivo in ("requirements.txt", "requirements-dev.txt"):
        faltando = sorted(declaradas - _travadas(arquivo))
        assert not faltando, f"{arquivo} não trava: {', '.join(faltando)}. Rode o pip-compile."


def test_os_DOIS_locks_travam_o_MESMO_conjunto_de_execucao():
    """O dev é o de produção mais as ferramentas, nunca menos."""
    so_na_producao = sorted(_travadas("requirements.txt") - _travadas("requirements-dev.txt"))
    assert not so_na_producao, f"fora do requirements-dev.txt: {', '.join(so_na_producao)}"
