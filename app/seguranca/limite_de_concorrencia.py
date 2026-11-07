"""Nunca entram mais pedidos do que há conexões: o resto espera aqui, sem ocupar thread.

Medido na etapa 9, com a pilha de todas as threads: as 40 do FastAPI paradas à espera de conexão,
e as 10 conexões presas em pedidos que só precisavam de uma thread para fazer o commit (o fim da
dependência com `yield` roda no threadpool). Nada andava até o tempo limite do pool, e o ciclo se
repetia a cada 10 s, com 40 respostas 503 por vez e a CPU em zero.

Com este limite, nenhuma thread espera conexão, e esse ciclo não tem como se formar.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger("painel_tecnologia.erros")

ESPERA_MAXIMA_NA_FILA = 20.0

#: Arquivos levam minutos e não seguram conexão enquanto trafegam; a sonda de saúde não usa banco.
_FORA_DA_FILA = (
    re.compile(r"^/api/saude$"),
    re.compile(r"^/api/ativos/[^/]+/evidencias(/[^/]+)?$"),
)
_CORPO_DO_503 = json.dumps(
    {"detalhe": "Muitos acessos neste momento. Tente de novo em instantes."},
    ensure_ascii=False,
).encode()


class LimiteDeConcorrenciaMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        simultaneos: int,
        espera_maxima: float = ESPERA_MAXIMA_NA_FILA,
    ) -> None:
        self.app = app
        self._simultaneos = simultaneos
        self._espera_maxima = espera_maxima
        self._semaforo: asyncio.Semaphore | None = None
        self._laco: asyncio.AbstractEventLoop | None = None

    def _do_laco_atual(self) -> asyncio.Semaphore:
        # O semáforo pertence a um laço; os testes abrem um laço por pedido.
        laco = asyncio.get_running_loop()
        if self._semaforo is None or self._laco is not laco:
            self._semaforo = asyncio.Semaphore(self._simultaneos)
            self._laco = laco
        return self._semaforo

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or any(p.match(scope["path"]) for p in _FORA_DA_FILA):
            await self.app(scope, receive, send)
            return
        semaforo = self._do_laco_atual()
        try:
            await asyncio.wait_for(semaforo.acquire(), self._espera_maxima)
        except TimeoutError:
            logger.error(
                "Fila de pedidos esgotada em %s",
                scope["path"],
                extra={"evento": "fila_esgotada"},
            )
            await _responder_503(send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            semaforo.release()


async def _responder_503(send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 503,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(_CORPO_DO_503)).encode()),
                (b"retry-after", b"5"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": _CORPO_DO_503})
