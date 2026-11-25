"""Rota de arquivo recusa sessão inválida antes de ler o corpo (auditoria de 25/11/2026).

Antes, o FastAPI lia o multipart inteiro (até 501 MiB, gravado em disco) e só então a
dependência respondia 401, com o pedido anônimo ocupando uma vaga da fila de arquivos.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.sessao_antes_do_corpo import SessaoAntesDoCorpoMiddleware
from app.configuracao import Configuracao, obter_configuracao
from app.seguranca import sessao_assinada
from main import app as aplicacao
from tests.test_acesso_http import SEGREDO, configuracao_real

EVIDENCIA = "/api/ativos/00000000-0000-0000-0000-000000000001/evidencias"


class Rota:
    def __init__(self):
        self.chamada = False
        self.mensagens: list[dict] = []

    async def __call__(self, _scope, receive, send):
        self.chamada = True
        while True:
            mensagem = await receive()
            self.mensagens.append(mensagem)
            if mensagem["type"] == "http.disconnect" or not mensagem.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


class Corpo:
    """Conta quantos pedaços do corpo foram lidos."""

    def __init__(self, pedacos=3):
        self.lidos = 0
        self.pedacos = pedacos

    async def __call__(self):
        self.lidos += 1
        return {"type": "http.request", "body": b"x" * 1024, "more_body": self.lidos < self.pedacos}


class Resposta:
    def __init__(self):
        self.mensagens: list[dict] = []

    async def __call__(self, mensagem):
        self.mensagens.append(mensagem)

    @property
    def status(self):
        return self.mensagens[0]["status"]

    @property
    def corpo(self):
        return json.loads(self.mensagens[1]["body"])


def _escopo(*, caminho=EVIDENCIA, metodo="POST", cookie=None, csrf=None, configuracao=None):
    cabecalhos = []
    if cookie:
        cabecalhos.append((b"cookie", f"{sessao_assinada.NOME_DO_COOKIE}={cookie}".encode()))
    if csrf:
        cabecalhos.append((b"x-csrf-token", csrf.encode()))
    app = SimpleNamespace(
        dependency_overrides={obter_configuracao: lambda: configuracao or configuracao_real()}
    )
    return {"type": "http", "method": metodo, "path": caminho, "headers": cabecalhos, "app": app}


def _sessao_valida():
    s = sessao_assinada.nova_sessao(uuid4())
    return sessao_assinada.assinar(s, SEGREDO), s.csrf


def _rodar(escopo, corpo=None, espera=60.0):
    rota, resposta, corpo = Rota(), Resposta(), corpo or Corpo()
    middleware = SessaoAntesDoCorpoMiddleware(rota, espera_entre_pedacos=espera)
    asyncio.run(middleware(escopo, corpo, resposta))
    return rota, resposta, corpo


def test_anonimo_leva_401_sem_ler_um_byte():
    rota, resposta, corpo = _rodar(_escopo())
    assert resposta.status == 401
    assert corpo.lidos == 0 and not rota.chamada
    assert "Entre novamente" in resposta.corpo["detalhe"]
    assert resposta.corpo["referencia"]


def test_cookie_assinado_com_outro_segredo_leva_401():
    s = sessao_assinada.nova_sessao(uuid4())
    forjado = sessao_assinada.assinar(s, "outro-segredo-com-mais-de-trinta-e-dois-caracteres")
    rota, resposta, corpo = _rodar(_escopo(cookie=forjado, csrf=s.csrf))
    assert resposta.status == 401 and corpo.lidos == 0 and not rota.chamada


def test_sessao_sem_token_anti_csrf_leva_403_sem_ler():
    cookie, _ = _sessao_valida()
    rota, resposta, corpo = _rodar(_escopo(cookie=cookie, csrf="outro"))
    assert resposta.status == 403 and corpo.lidos == 0 and not rota.chamada


def test_sessao_valida_segue_para_a_rota_com_o_corpo_inteiro():
    cookie, csrf = _sessao_valida()
    rota, resposta, corpo = _rodar(_escopo(cookie=cookie, csrf=csrf))
    assert resposta.status == 200 and rota.chamada and corpo.lidos == 3


@pytest.mark.parametrize(
    "caminho",
    [
        "/api/importacoes-da-varredura",
        "/api/importacoes-da-varredura/00000000-0000-0000-0000-000000000002/aplicacao",
    ],
)
def test_a_importacao_tambem_confere_antes(caminho):
    rota, resposta, corpo = _rodar(_escopo(caminho=caminho))
    assert resposta.status == 401 and corpo.lidos == 0 and not rota.chamada


@pytest.mark.parametrize(
    ("caminho", "metodo"),
    [(EVIDENCIA + "/e", "GET"), ("/api/organizacao/torres", "POST"), (EVIDENCIA, "OPTIONS")],
)
def test_outras_rotas_ficam_com_a_dependencia(caminho, metodo):
    rota, _, _ = _rodar(_escopo(caminho=caminho, metodo=metodo))
    assert rota.chamada


def test_com_o_mock_ligado_nao_ha_cookie_para_conferir():
    mock = Configuracao(_env_file=None, auth_mock=True)
    rota, resposta, _ = _rodar(_escopo(configuracao=mock))
    assert resposta.status == 200 and rota.chamada


def test_envio_parado_vira_desconexao_e_devolve_a_vaga():
    cookie, csrf = _sessao_valida()

    async def parado():
        await asyncio.sleep(3600)

    rota, _, _ = _rodar(_escopo(cookie=cookie, csrf=csrf), corpo=parado, espera=0.05)
    assert rota.mensagens == [{"type": "http.disconnect"}]


def test_a_aplicacao_recusa_o_anonimo_antes_do_corpo():
    """De ponta: o 401 sai do middleware, com o corpo de 3 MiB sem ser lido pela rota."""
    aplicacao.dependency_overrides[obter_configuracao] = configuracao_real
    try:
        resposta = TestClient(aplicacao).post(
            EVIDENCIA,
            data={"pergunta_id": "x"},
            files={"arquivo": ("a.pdf", b"%PDF-" + b"0" * (3 * 1024 * 1024), "application/pdf")},
        )
    finally:
        aplicacao.dependency_overrides.clear()
    assert resposta.status_code == 401
    assert resposta.headers["connection"] == "close"
    assert SessaoAntesDoCorpoMiddleware in [m.cls for m in aplicacao.user_middleware]


def test_cabecalho_repetido_vale_o_primeiro_como_na_rota():
    """Revisão do Codex: cookie ou token inválido seguido de um válido não passa daqui."""
    cookie, csrf = _sessao_valida()
    escopo = _escopo(cookie=cookie, csrf=csrf)
    escopo["headers"] = [
        (b"cookie", f"{sessao_assinada.NOME_DO_COOKIE}=lixo".encode()),
        *escopo["headers"],
    ]
    rota, resposta, corpo = _rodar(escopo)
    assert resposta.status == 401 and corpo.lidos == 0 and not rota.chamada

    escopo = _escopo(cookie=cookie, csrf=csrf)
    escopo["headers"] = [(b"x-csrf-token", b"errado"), *escopo["headers"]]
    rota, resposta, corpo = _rodar(escopo)
    assert resposta.status == 403 and corpo.lidos == 0 and not rota.chamada