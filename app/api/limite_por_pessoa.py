"""Uma pessoa não ocupa a fila de todos (auditoria de segurança de 25/11/2026).

A fila de telas tem 8 vagas por réplica (`limite_de_concorrencia`), e o limite de taxa por
pessoa conta pedidos por segundo, não pedidos em andamento. Uma só pessoa com 8 leituras
pesadas ao mesmo tempo (o CSV de objetos de um ativo muito ligado, o impacto) segurava as 8
vagas e deixava todo mundo esperando até o 503.

Aqui cada pessoa tem no máximo `POR_PESSOA` pedidos em andamento; os outros dela esperam a
vez nesta fila própria, sem ocupar vaga da fila de todos. Quem é identificado é a sessão do
cookie assinado, conferida sem banco. Pedido sem sessão válida passa direto: a dependência
da rota responde 401 sem custo.
"""

from __future__ import annotations

import asyncio
import json

from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Receive, Scope, Send

from app.configuracao import Configuracao, obter_configuracao
from app.seguranca import sessao_assinada

#: Uma tela do front dispara algumas leituras juntas; quatro deixam a tela fluir e ainda
#: sobram vagas para os outros.
POR_PESSOA = 4
ESPERA_MAXIMA = 20.0

_CORPO_DO_503 = json.dumps(
    {"detalhe": "Muitos pedidos seus em andamento. Tente de novo em instantes."},
    ensure_ascii=False,
).encode()


class LimitePorPessoaMiddleware:
    def __init__(
        self, app: ASGIApp, *, por_pessoa: int = POR_PESSOA, espera_maxima: float = ESPERA_MAXIMA
    ) -> None:
        self.app = app
        self.por_pessoa = por_pessoa
        self.espera_maxima = espera_maxima
        self._filas: dict[str, tuple[asyncio.Semaphore, int]] = {}
        self._laco: asyncio.AbstractEventLoop | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Entrar e sair não esperam a vez: um logout preso atrás de leituras longas, ou em
        # 503, deixaria a sessão valendo (revisão do Codex).
        if scope.get("path", "").startswith("/api/auth/"):
            await self.app(scope, receive, send)
            return
        pessoa = _pessoa_do_cookie(scope)
        if pessoa is None:
            await self.app(scope, receive, send)
            return

        semaforo = self._entrar(pessoa)
        try:
            try:
                await asyncio.wait_for(semaforo.acquire(), self.espera_maxima)
            except TimeoutError:
                await _responder_503(send)
                return
            try:
                await self.app(scope, receive, send)
            finally:
                semaforo.release()
        finally:
            self._sair(pessoa)

    def _entrar(self, pessoa: str) -> asyncio.Semaphore:
        # O semáforo pertence a um laço; os testes abrem um laço por pedido.
        laco = asyncio.get_running_loop()
        if self._laco is not laco:
            self._filas = {}
            self._laco = laco
        semaforo, usando = self._filas.get(pessoa, (None, 0))
        if semaforo is None:
            semaforo = asyncio.Semaphore(self.por_pessoa)
        self._filas[pessoa] = (semaforo, usando + 1)
        return semaforo

    def _sair(self, pessoa: str) -> None:
        # Sem quem use, a entrada sai: o dicionário não cresce com cada pessoa que passou.
        semaforo, usando = self._filas.get(pessoa, (None, 0))
        if semaforo is None:
            return
        if usando <= 1:
            del self._filas[pessoa]
        else:
            self._filas[pessoa] = (semaforo, usando - 1)


def _configuracao_do_app(scope: Scope) -> Configuracao:
    # A mesma configuração das rotas, inclusive a trocada nos testes por `dependency_overrides`.
    app = scope.get("app")
    sobrescritas = getattr(app, "dependency_overrides", {}) or {}
    return sobrescritas.get(obter_configuracao, obter_configuracao)()


def _pessoa_do_cookie(scope: Scope) -> str | None:
    cabecalho = ""
    for nome, valor in scope.get("headers", []):
        if nome.lower() == b"cookie":
            cabecalho = valor.decode("latin-1")
            break
    if not cabecalho:
        return None
    valor = cookie_parser(cabecalho).get(sessao_assinada.NOME_DO_COOKIE)
    if not valor:
        return None
    try:
        atual = sessao_assinada.ler(valor, _configuracao_do_app(scope).sessao_secreta)
    except sessao_assinada.SessaoInvalida:
        return None
    return str(atual.usuario_id)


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
