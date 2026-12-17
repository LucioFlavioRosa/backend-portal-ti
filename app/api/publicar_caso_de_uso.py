"""Publica um caso de uso como rota, sem repetir a função da rota que só repassa a chamada."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencias import exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.dominio.identidade import UsuarioAtual


def publicar(  # noqa: PLR0913
    rotas: APIRouter,
    metodo: str,
    caminho: str,
    acao: Callable[..., Any],
    *,
    bandeira: str,
    status_code: int = status.HTTP_200_OK,
) -> None:
    """Publica o caso de uso como rota HTTP com a sessão e a bandeira (rota, endpoint, expor).

    A assinatura da rota é a do caso de uso: o parâmetro `Session` vira a sessão do pedido, o
    `UsuarioAtual` vira quem tem a bandeira, e o resto (id do caminho, corpo) segue para o
    FastAPI como está. Sem `UsuarioAtual`, a bandeira é cobrada assim mesmo. A descrição no
    OpenAPI é o docstring do caso de uso.

    Args:
        metodo: o verbo HTTP, como "POST".
        acao: o caso de uso, com anotações de tipo em todos os parâmetros.
        bandeira: a bandeira do papel que a rota exige (403 sem ela).
        status_code: o código do sucesso; 204 devolve corpo vazio.
    """
    assinatura = inspect.signature(acao, eval_str=True)
    quem = Annotated[UsuarioAtual, Depends(exigir_bandeira(bandeira))]
    trocas = {Session: SessaoDoPedido, UsuarioAtual: quem}
    parametros = [
        p.replace(
            kind=inspect.Parameter.KEYWORD_ONLY, annotation=trocas.get(p.annotation, p.annotation)
        )
        for p in assinatura.parameters.values()
    ]
    if not any(p.annotation is UsuarioAtual for p in assinatura.parameters.values()):
        parametros.append(
            inspect.Parameter("_usuario", inspect.Parameter.KEYWORD_ONLY, annotation=quem)
        )

    def rota(**argumentos: Any) -> Any:  # noqa: ANN401
        argumentos.pop("_usuario", None)
        return acao(**argumentos)

    rota.__signature__ = assinatura.replace(parameters=parametros)  # type: ignore[attr-defined]
    rota.__name__ = acao.__name__
    rota.__doc__ = acao.__doc__
    rotas.add_api_route(caminho, rota, methods=[metodo], status_code=status_code)
