"""Nunca mais pedidos em andamento do que conexões: é o que impede a API de parar no pico."""

import asyncio
import json

import anyio
import pytest
from fastapi.testclient import TestClient

from app.banco.sessao import MAXIMO_EXTRA, PEDIDOS_SIMULTANEOS, TAMANHO_DO_POOL
from app.seguranca.limite_de_concorrencia import (
    ARQUIVOS_SIMULTANEOS,
    DOWNLOADS_SIMULTANEOS,
    LimiteDeConcorrenciaMiddleware,
)
from main import app as aplicacao


def _escopo(caminho="/api/inicio", metodo="GET"):
    return {"type": "http", "method": metodo, "path": caminho, "headers": []}


class Destino:
    """Um pedido que fica em andamento até ser liberado."""

    def __init__(self):
        self.andando = 0
        self.pico = 0
        self.liberar = asyncio.Event()

    async def __call__(self, _scope, _receive, send):
        self.andando += 1
        self.pico = max(self.pico, self.andando)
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


def test_nao_passa_do_limite_e_todos_terminam():
    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(destino, simultaneos=3, espera_maxima=5)
        respostas = [Resposta() for _ in range(10)]
        tarefas = [asyncio.create_task(m(_escopo(), _receber, r)) for r in respostas]
        await _deixar_andar()
        assert destino.andando == 3
        destino.liberar.set()
        await asyncio.gather(*tarefas)
        assert destino.pico == 3
        assert [r.status for r in respostas] == [200] * 10

    asyncio.run(cenario())


def test_fila_esgotada_responde_503_com_retry_after():
    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(destino, simultaneos=1, espera_maxima=0.05)
        primeiro = asyncio.create_task(m(_escopo(), _receber, Resposta()))
        await _deixar_andar()
        r = Resposta()
        await m(_escopo(), _receber, r)
        assert r.status == 503
        assert (b"retry-after", b"5") in r.mensagens[0]["headers"]
        assert "Tente de novo" in json.loads(r.mensagens[1]["body"])["detalhe"]
        destino.liberar.set()
        await primeiro

    asyncio.run(cenario())


def test_erro_no_pedido_devolve_a_vaga():
    async def cenario():
        async def falha(_s, _r, _e):
            raise ValueError

        m = LimiteDeConcorrenciaMiddleware(falha, simultaneos=1, espera_maxima=0.05)
        for _ in range(3):
            with pytest.raises(ValueError):
                await m(_escopo(), _receber, Resposta())

    asyncio.run(cenario())


def test_cliente_que_desistiu_devolve_a_vaga():
    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(destino, simultaneos=1, espera_maxima=5)
        tarefa = asyncio.create_task(m(_escopo(), _receber, Resposta()))
        await _deixar_andar()
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        destino.liberar.set()
        r = Resposta()
        await m(_escopo(), _receber, r)
        assert r.status == 200

    asyncio.run(cenario())


def test_a_sonda_nao_entra_em_fila():
    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(destino, simultaneos=1, espera_maxima=0.05)
        tarefas = [
            asyncio.create_task(m(_escopo("/api/saude"), _receber, Resposta())) for _ in range(5)
        ]
        await _deixar_andar()
        assert destino.andando == 5
        destino.liberar.set()
        await asyncio.gather(*tarefas)

    asyncio.run(cenario())


@pytest.mark.parametrize(
    ("caminho", "metodo"),
    [("/api/ativos/abc/evidencias", "POST"), ("/api/ativos/abc/evidencias/d", "GET")],
)
def test_arquivos_tem_fila_propria_e_nao_tomam_a_vaga_das_telas(caminho, metodo):
    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(
            destino, simultaneos=1, arquivos=2, downloads=2, espera_maxima=0.05
        )
        arquivos = [
            asyncio.create_task(m(_escopo(caminho, metodo), _receber, Resposta()))
            for _ in range(2)
        ]
        await _deixar_andar()
        assert destino.andando == 2

        # A terceira transferência espera e desiste; os arquivos lentos não passam do teto.
        terceira = Resposta()
        # Sem o teto ela entraria e ficaria presa: o limite faz o teste falhar em vez de travar.
        await asyncio.wait_for(m(_escopo(caminho, metodo), _receber, terceira), 2)
        assert terceira.status == 503
        assert destino.andando == 2

        # A tela ainda entra: arquivo lento não toma a vaga dela.
        tela = asyncio.create_task(m(_escopo(), _receber, Resposta()))
        await _deixar_andar()
        assert destino.andando == 3
        destino.liberar.set()
        await asyncio.gather(*arquivos, tela)

    asyncio.run(cenario())


@pytest.mark.parametrize("caminho", ["/api/ativos", "/api/ativos/abc", "/api/ativos/abc/paisagem"])
def test_rotas_do_inventario_entram_na_fila(caminho):
    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(destino, simultaneos=1, espera_maxima=5)
        tarefas = [asyncio.create_task(m(_escopo(caminho), _receber, Resposta())) for _ in range(3)]
        await _deixar_andar()
        assert destino.andando == 1
        destino.liberar.set()
        await asyncio.gather(*tarefas)

    asyncio.run(cenario())


def test_o_limite_cabe_no_pool_e_no_threadpool():
    """A garantia inteira é esta conta: mudar o pool sem o limite traz o travamento de volta."""
    assert PEDIDOS_SIMULTANEOS < TAMANHO_DO_POOL + MAXIMO_EXTRA


def test_o_limite_cabe_no_threadpool():
    async def cenario():
        return anyio.to_thread.current_default_thread_limiter().total_tokens

    # Arquivo lento ocupa thread: somados, telas e arquivos precisam deixar folga no threadpool.
    total = PEDIDOS_SIMULTANEOS + ARQUIVOS_SIMULTANEOS + DOWNLOADS_SIMULTANEOS
    assert total < asyncio.run(cenario())


def test_a_aplicacao_usa_o_limite():
    assert LimiteDeConcorrenciaMiddleware in [m.cls for m in aplicacao.user_middleware]
    assert TestClient(aplicacao).get("/api/saude").status_code == 200


def test_envios_parados_nao_tiram_a_vaga_de_baixar():
    """Oito envios presos deixavam o download de evidência em 503 (auditoria de 25/11/2026)."""

    async def cenario():
        destino = Destino()
        m = LimiteDeConcorrenciaMiddleware(
            destino, simultaneos=1, arquivos=2, downloads=2, espera_maxima=0.05
        )
        envios = [
            asyncio.create_task(
                m(_escopo("/api/ativos/abc/evidencias", "POST"), _receber, Resposta())
            )
            for _ in range(2)
        ]
        await _deixar_andar()
        baixar = asyncio.create_task(
            m(_escopo("/api/ativos/abc/evidencias/e", "GET"), _receber, Resposta())
        )
        await _deixar_andar()
        assert destino.andando == 3
        destino.liberar.set()
        await asyncio.gather(*envios, baixar)

    asyncio.run(cenario())