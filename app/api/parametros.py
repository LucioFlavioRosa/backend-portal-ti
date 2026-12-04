"""Os parâmetros de query que mais de uma rota repete (página de lista paginada)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Query

#: Teto da página: muito acima de qualquer lista real, e longe do estouro do inteiro no banco.
PAGINA_MAXIMA = 100_000

#: A página da lista (paginação, offset, página seguinte), de 1 ao teto.
Pagina = Annotated[int, Query(ge=1, le=PAGINA_MAXIMA)]
#: A página, opcional: sem ela, a rota devolve tudo.
PaginaOpcional = Annotated[int | None, Query(ge=1, le=PAGINA_MAXIMA)]
