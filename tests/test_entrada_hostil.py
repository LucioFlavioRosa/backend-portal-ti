"""Guarda da classe inteira: entrada hostil não derruba nenhuma rota (nenhum 5xx).

Percorre o OpenAPI do app e, com uma sessão de superusuário e um ativo real, manda:
  * caractere nulo (NUL) em cada parâmetro de query e de caminho;
  * NUL em cada texto do corpo JSON, com os demais campos preenchidos;
  * número enorme em cada parâmetro inteiro de query (estouro de `pagina` e `limite`).

Uma rota nova entra sozinha na varredura.
"""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.entrada_sem_nulo import TEXTO_COM_NULO, _ler_corpo, campo_com_nulo
from app.api.parametros import PAGINA_MAXIMA
from app.banco.sessao import obter_sessao
from app.configuracao import obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from app.seguranca.protecao_http import TAMANHO_MAXIMO_DO_CORPO
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)

NULO = "a\x00b"
ENORME = 10**20
#: Login, saída e retorno do SSO mexem na própria sessão do teste, não em dado.
FORA = ("/api/auth/",)
METODOS = ("get", "post", "put", "patch", "delete")


@pytest.fixture
def sessao():
    conexao = _engine.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()


@pytest.fixture
def cliente(sessao):
    limpar_todos()
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = configuracao_real
    try:
        # Um 500 tem de aparecer como resposta, não como exceção do teste.
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()
        limpar_todos()


def _esquema() -> dict:
    return app.openapi()


def _resolver(no: dict, componentes: dict) -> dict:
    while "$ref" in no:
        no = componentes[no["$ref"].rsplit("/", 1)[-1]]
    if "anyOf" in no:
        opcoes = [o for o in no["anyOf"] if o.get("type") != "null"]
        no = _resolver(opcoes[0], componentes) if opcoes else {"type": "null"}
    if "allOf" in no:
        no = _resolver(no["allOf"][0], componentes)
    return no


def _exemplo(no: dict, componentes: dict, profundidade: int = 0) -> object:  # noqa: PLR0911
    """Um valor plausível para o esquema: os demais campos do corpo, válidos o bastante."""
    no = _resolver(no, componentes)
    if "enum" in no:
        return no["enum"][0]
    if "const" in no:
        return no["const"]
    tipo = no.get("type")
    if tipo == "object" or "properties" in no:
        if profundidade > 4:
            return {}
        return {
            k: _exemplo(v, componentes, profundidade + 1)
            for k, v in no.get("properties", {}).items()
        }
    if tipo == "array":
        return [_exemplo(no.get("items", {}), componentes, profundidade + 1)]
    if tipo == "integer":
        return max(1, no.get("minimum", 1))
    if tipo == "number":
        return 1
    if tipo == "boolean":
        return False
    if tipo == "string":
        formato = no.get("format")
        if formato == "uuid":
            return str(uuid4())
        if formato == "date":
            return "2026-01-01"
        if formato == "date-time":
            return "2026-01-01T00:00:00Z"
        return "texto"
    return None


def _textos(valor: object, caminho: tuple = ()) -> Iterator[tuple]:
    """Os caminhos de cada texto do corpo de exemplo."""
    if isinstance(valor, str):
        yield caminho
    elif isinstance(valor, dict):
        for k, v in valor.items():
            yield from _textos(v, (*caminho, k))
    elif isinstance(valor, list):
        for i, v in enumerate(valor):
            yield from _textos(v, (*caminho, i))


def _com(valor: object, caminho: tuple, novo: object) -> object:
    if not caminho:
        return novo
    copia = copy.deepcopy(valor)
    alvo = copia
    for passo in caminho[:-1]:
        alvo = alvo[passo]
    alvo[caminho[-1]] = novo
    return copia


def _operacoes() -> Iterator[tuple[str, str, dict]]:
    for caminho, item in _esquema()["paths"].items():
        if caminho.startswith(FORA):
            continue
        for metodo in METODOS:
            if metodo in item:
                yield caminho, metodo, item[metodo]


def _url(caminho: str, operacao: dict, ativo_id: str, troca: dict[str, str]) -> str:
    for p in operacao.get("parameters", []):
        if p["in"] == "path":
            formato = p.get("schema", {}).get("format")
            valor = troca.get(p["name"], ativo_id if formato == "uuid" else "x")
            caminho = caminho.replace("{" + p["name"] + "}", valor)
    return caminho


def _corpo_json(operacao: dict, componentes: dict) -> dict | None:
    conteudo = operacao.get("requestBody", {}).get("content", {})
    if "application/json" not in conteudo:
        return None
    return _exemplo(conteudo["application/json"]["schema"], componentes)


def _pedidos(ativo_id: str) -> Iterator[tuple[str, str, str, dict, object]]:
    """(descrição, método, url, query, corpo) de cada pedido hostil."""
    componentes = _esquema().get("components", {}).get("schemas", {})
    for caminho, metodo, operacao in _operacoes():
        corpo = _corpo_json(operacao, componentes)
        url = _url(caminho, operacao, ativo_id, {})
        for p in operacao.get("parameters", []):
            if p["in"] == "path":
                hostil = _url(caminho, operacao, ativo_id, {p["name"]: "a%00b"})
                yield f"{metodo} {caminho} path {p['name']}", metodo, hostil, {}, corpo
            elif p["in"] == "query":
                yield f"{metodo} {caminho} ?{p['name']}", metodo, url, {p["name"]: NULO}, corpo
                if _resolver(p.get("schema", {}), componentes).get("type") == "integer":
                    yield (
                        f"{metodo} {caminho} ?{p['name']}=enorme",
                        metodo,
                        url,
                        {p["name"]: str(ENORME)},
                        corpo,
                    )
        if corpo is not None:
            for alvo in _textos(corpo):
                hostil = _com(corpo, alvo, NULO)
                yield (
                    f"{metodo} {caminho} corpo {'.'.join(map(str, alvo))}",
                    metodo,
                    url,
                    {},
                    hostil,
                )


def test_entrada_hostil_nao_derruba_nenhuma_rota(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ativo_id = apoio.registrar(cliente, csrf)["id"]

    falhas = []
    total = 0
    for descricao, metodo, url, query, corpo in _pedidos(ativo_id):
        total += 1
        # Cada pedido num savepoint: um erro de banco não contamina os seguintes.
        ponto = sessao.begin_nested()
        resposta = cliente.request(
            metodo.upper(),
            url,
            params=query,
            json=corpo if metodo != "get" else None,
            headers=csrf,
        )
        if resposta.status_code >= 500:
            falhas.append(f"{descricao}: {resposta.status_code} {resposta.text[:120]}")
        if ponto.is_active:
            ponto.rollback()

    assert not falhas, f"{len(falhas)} de {total} pedidos deram 5xx:\n" + "\n".join(falhas)
    assert total > 200, f"a varredura gerou só {total} pedidos: o OpenAPI mudou de forma?"


def test_nulo_no_corpo_diz_o_campo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(descricao="faz\x00algo")

    resposta = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert resposta.status_code == 422
    assert resposta.json()["detalhe"] == TEXTO_COM_NULO
    assert resposta.json()["campo"] == "descricao"


def test_nulo_na_query_diz_o_parametro(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao)

    resposta = cliente.get("/api/pessoas", params={"q": NULO})

    assert resposta.status_code == 422
    assert resposta.json() == {
        "detalhe": TEXTO_COM_NULO,
        "campo": "q",
        "referencia": resposta.json()["referencia"],
    }


def test_nulo_em_item_de_lista_e_em_chave():
    assert campo_com_nulo({"funcoes": ["P001", "x\x00"]}) == ("funcoes", "1")
    assert campo_com_nulo({"respostas": {"a\x00": "sim"}}) == ("respostas", "a")
    assert campo_com_nulo({"nome": "ok", "n": 1, "lista": [None, True]}) is None


def test_json_invalido_nao_aponta_posicao_como_campo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)

    resposta = cliente.post(
        "/api/ativos",
        content=b'{"nome": "x",',
        headers={**csrf, "content-type": "application/json"},
    )

    assert resposta.status_code == 422
    assert resposta.json()["campo"] is None
    assert "JSON válido" in resposta.json()["detalhe"]


@pytest.mark.parametrize(
    "url",
    [
        "/api/ativos?pagina={n}&limite=10",
        "/api/ativos/{id}/detalhes-da-varredura/objetos?pagina={n}",
    ],
)
def test_pagina_enorme_e_recusada_sem_estourar(cliente, sessao, url):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ativo_id = apoio.registrar(cliente, csrf)["id"]

    resposta = cliente.get(url.format(n="99999999999999999999", id=ativo_id))

    assert resposta.status_code == 422
    assert resposta.json()["campo"] == "pagina"
    assert cliente.get(url.format(n=PAGINA_MAXIMA, id=ativo_id)).status_code == 200


@pytest.mark.parametrize(
    ("nome", "corpo"),
    [
        ("surrogate solto", lambda c: json.dumps(c).encode()),
        ("utf-16", lambda c: json.dumps(c).encode("utf-16-le")),
    ],
)
def test_caractere_invalido_em_outra_forma_diz_o_campo(cliente, sessao, nome, corpo):
    csrf = apoio.entra_com_papel(cliente, sessao)
    texto = "a\ud800b" if nome == "surrogate solto" else "a\x00b"

    resposta = cliente.post(
        "/api/ativos",
        content=corpo(apoio.corpo_do_registro(descricao=texto)),
        headers={**csrf, "content-type": "application/json"},
    )

    assert resposta.status_code == 422, resposta.text
    assert resposta.json()["campo"] == "descricao"


def test_json_fundo_demais_com_nulo_nao_derruba(cliente):
    fundo = b"[" * 100_000 + rb'"\u0000"' + b"]" * 100_000

    resposta = cliente.post(
        "/api/ativos", content=fundo, headers={"content-type": "application/json"}
    )

    assert resposta.status_code < 500


def test_chave_enorme_com_nulo_volta_cortada():
    assert campo_com_nulo({"x" * 5000 + "\x00": 1}) == ("x" * 100,)


async def _mensagens(*mensagens):
    fila = list(mensagens)

    async def receive():
        return fila.pop(0)

    return receive, fila


def test_guarda_le_so_ate_o_teto_e_para_no_cliente_que_caiu():
    pedaco = b"x" * (TAMANHO_MAXIMO_DO_CORPO // 2 + 1)

    async def ler(*mensagens):
        receive, fila = await _mensagens(*mensagens)
        lidas, como = await _ler_corpo(receive, TAMANHO_MAXIMO_DO_CORPO)
        return len(lidas), como, len(fila)

    parte = {"type": "http.request", "body": pedaco, "more_body": True}
    assert asyncio.run(ler(parte, parte, parte, parte)) == (2, "grande", 2)
    assert asyncio.run(ler(parte, {"type": "http.disconnect"})) == (2, "caiu", 0)
