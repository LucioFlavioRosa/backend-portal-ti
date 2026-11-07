"""Toda escrita que deu certo invalida as telas desta instância."""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.casos_de_uso.cache_de_leituras import invalidar_todos

SO_LEITURA = frozenset({"GET", "HEAD", "OPTIONS"})


class InvalidarLeiturasMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in SO_LEITURA:
            await self.app(scope, receive, send)
            return

        async def enviar(mensagem: Message) -> None:
            # Antes de a resposta sair: quem recebe o 200 e relê já precisa ver a escrita.
            if mensagem["type"] == "http.response.start" and mensagem["status"] < 400:
                invalidar_todos()
            await send(mensagem)

        await self.app(scope, receive, enviar)
