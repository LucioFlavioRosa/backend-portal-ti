"""Todas as rotas do app, inclusive as dos routers incluídos.

Desde o FastAPI 0.162, `app.routes` guarda cada router incluído num objeto próprio,
e as rotas dele só aparecem por `effective_route_contexts()`. Percorrer `app.routes`
direto enxerga só as rotas declaradas no `main.py`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.routing import Route


@dataclass(frozen=True)
class Rota:
    caminho: str
    metodos: frozenset[str]
    #: Nulo nas rotas do Starlette (documentação), que não têm dependências.
    dependant: Dependant | None


def rotas_do_app(app) -> Iterator[Rota]:
    for r in app.routes:
        if isinstance(r, APIRoute):
            yield Rota(r.path, frozenset(r.methods), r.dependant)
        elif isinstance(r, Route):
            yield Rota(r.path, frozenset(r.methods or ()), None)
        elif hasattr(r, "effective_route_contexts"):
            for c in r.effective_route_contexts():
                yield Rota(c.path, frozenset(c.methods), c.dependant)
        else:
            # `Mount` e subapps teriam rotas que esta varredura não vê: falhar é melhor
            # do que conferir menos do que parece.
            raise TypeError(f"Tipo de rota que a varredura não percorre: {type(r).__name__}")
