"""Uma pessoa não ocupa a fila de todos (auditoria de segurança de 25/11/2026)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

from app.api.limite_por_pessoa import LimitePorPessoaMiddleware
from app.configuracao import obter_configuracao
from app.seguranca import sessao_assinada
from main import app as aplicacao
from tests.test_acesso_http import SEGREDO, configuracao_real

_APP = SimpleNamespace(dependency_overrides={obter_configuracao: configuracao_real})


def _escopo(cookie=None):
    cabecalhos = []
    if cookie:
        cabecalhos.append((b"cookie", f"{sessao_assinada.NOME_DO_COOKIE}={cookie}".encode()))
    return {
        "type": "http",
        "method": "GET",
        "path": "/api/inicio",
        "headers": cabecalhos,
        "app": _APP,
    }


def _cookie(usuario_id=None):
    return sessao_assinada.assinar(sessao_assinada.nova_sessao(usuario_id or uuid4()), SEGREDO)


class Destino:
    def __init__(self):
        self.andando = 0
        self.liberar = asyncio.Event()

    async def __call__(self, _scope, _receive, send):
        self.andando += 1
        try:
            await self.liberar.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})
        finally:
            self.andando -= 1


class Resposta:
    def __init__(self):
        self.mensagens = []

    async def __call__(self, mensagem):
        self.mensagens.append(mensagem)

    @property
    def status(self):
        return self.mensagens[0]["status"] if self.mensagens else None


async def _receber():
    return {"type": "http.request"}


async def _deixar_andar():
    for _ in range(20):
        await asyncio.sleep(0)


def test_a_mesma_pessoa_espera_a_vez_e_a_outra_entra():
    async def cenario():
        destino = Destino()
        m = LimitePorPessoaMiddleware(destino, por_pessoa=2, espera_maxima=5)
        uma = _cookie()
        dela = [asyncio.create_task(m(_escopo(uma), _receber, Resposta())) for _ in range(4)]
        await _deixar_andar()
        assert destino.andando == 2

        outra = asyncio.create_task(m(_escopo(_cookie()), _receber, Resposta()))
        await _deixar_andar()
        assert destino.andando == 3

        destino.liberar.set()
        await asyncio.gather(*dela, outra)
        assert m._filas == {}

    asyncio.run(cenario())


def test_espera_esgotada_responde_503():
    async def cenario():
        destino = Destino()
        m = LimitePorPessoaMiddleware(destino, por_pessoa=1, espera_maxima=0.05)
        cookie = _cookie()
        primeiro = asyncio.create_task(m(_escopo(cookie), _receber, Resposta()))
        await _deixar_andar()
        r = Resposta()
        await m(_escopo(cookie), _receber, r)
        assert r.status == 503
        assert "pedidos seus" in json.loads(r.mensagens[1]["body"])["detalhe"]
        destino.liberar.set()
        await primeiro

    asyncio.run(cenario())


def test_sem_sessao_valida_passa_direto():
    """Sem cookie, ou com cookie forjado, a dependência da rota responde 401."""

    async def cenario():
        destino = Destino()
        m = LimitePorPessoaMiddleware(destino, por_pessoa=1, espera_maxima=5)
        forjado = sessao_assinada.assinar(
            sessao_assinada.nova_sessao(uuid4()), "outro-segredo-com-mais-de-trinta-e-dois"
        )
        tarefas = [
            asyncio.create_task(m(_escopo(c), _receber, Resposta()))
            for c in (None, None, forjado, forjado)
        ]
        await _deixar_andar()
        assert destino.andando == 4
        destino.liberar.set()
        await asyncio.gather(*tarefas)

    asyncio.run(cenario())


def test_a_aplicacao_usa_o_limite_por_pessoa():
    assert LimitePorPessoaMiddleware in [m.cls for m in aplicacao.user_middleware]


def test_entrar_e_sair_nao_esperam_a_vez():
    """Revisão do Codex: o logout preso na fila deixava a sessão valendo."""

    async def cenario():
        destino = Destino()
        m = LimitePorPessoaMiddleware(destino, por_pessoa=1, espera_maxima=5)
        cookie = _cookie()
        ocupando = asyncio.create_task(m(_escopo(cookie), _receber, Resposta()))
        await _deixar_andar()
        sair = {**_escopo(cookie), "method": "POST", "path": "/api/auth/logout"}
        saindo = asyncio.create_task(m(sair, _receber, Resposta()))
        await _deixar_andar()
        assert destino.andando == 2
        destino.liberar.set()
        await asyncio.gather(ocupando, saindo)

    asyncio.run(cenario())