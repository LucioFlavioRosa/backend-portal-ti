"""Recusa o caractere inválido (nulo `\\u0000`, surrogate solto) em todo texto que entra pela API.

O Postgres não guarda NUL em `text` e o driver não codifica surrogate solto: sem esta
guarda, o pedido chega ao banco e vira 500. Confere o caminho, a query string e o corpo
JSON num só lugar, antes da rota (e da autenticação), e responde 422 com o campo, no
formato de toda recusa de entrada.

Fica por dentro do limite de corpo. Lê o corpo JSON até o teto comum (1 MiB): acima dele
só passam as rotas de arquivo, que não leem JSON, e o corpo segue sem conferência.
"""

from __future__ import annotations

import json
import re
from collections import deque

from starlette.datastructures import Headers, QueryParams
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.erros import resposta_de_entrada_invalida
from app.seguranca.protecao_http import (
    TAMANHO_MAXIMO_DO_CORPO,
    CorpoGrandeDemais,
    responder_grande_demais,
)

NULO = "\x00"
TEXTO_COM_NULO = "O texto contém um caractere inválido."
_INVALIDO = re.compile("[\x00\ud800-\udfff]")
#: Sinal de caractere inválido nos bytes: o escape `\u0000` ou `\ud8..`-`\udf..`, ou o
#: byte zero (que todo JSON em UTF-16 ou UTF-32 tem).
_SUSPEITO = re.compile(rb"\\u(?:0000|[dD][89a-fA-F])|\x00")
_CHAVE_MAXIMA = 100


def texto_invalido(texto: str) -> bool:
    """Diz se o texto tem caractere que o banco não guarda (nulo, NUL, surrogate solto)."""
    return _INVALIDO.search(texto) is not None


def campo_com_nulo(valor: object, caminho: tuple[str, ...] = ()) -> tuple[str, ...] | None:
    """Acha o primeiro texto com caractere inválido num JSON lido (nulo, NUL, surrogate).

    Confere as chaves dos objetos também: elas viram nome de pergunta e de produto.

    Args:
        valor: o JSON já convertido (dict, list, str, número, nulo).
        caminho: onde `valor` está; a chamada de fora não passa nada.
    Returns:
        O caminho até o texto (`("itens", "2")`; vazio se for o próprio valor), ou nulo se
        não houver. Chave inválida volta limpa e cortada em 100 caracteres.
    """
    if isinstance(valor, str):
        return caminho if texto_invalido(valor) else None
    if isinstance(valor, dict):
        for chave, item in valor.items():
            if texto_invalido(chave):
                return (*caminho, _INVALIDO.sub("", chave)[:_CHAVE_MAXIMA])
            achado = campo_com_nulo(item, (*caminho, chave[:_CHAVE_MAXIMA]))
            if achado is not None:
                return achado
    if isinstance(valor, list):
        for i, item in enumerate(valor):
            achado = campo_com_nulo(item, (*caminho, str(i)))
            if achado is not None:
                return achado
    return None


def _nulo_na_url(scope: Scope) -> tuple[bool, str | None]:
    if texto_invalido(scope.get("path", "")):
        return True, None
    for chave, valor in QueryParams(scope.get("query_string", b"")).multi_items():
        if texto_invalido(chave) or texto_invalido(valor):
            return True, _INVALIDO.sub("", chave)[:_CHAVE_MAXIMA] or None
    return False, None


def _e_json(scope: Scope) -> bool:
    tipo = Headers(scope=scope).get("content-type", "").split(";")[0].strip().lower()
    return tipo == "application/json" or tipo.endswith("+json")


class EntradaSemNuloMiddleware:
    """Responde 422 ao caractere inválido na URL ou no corpo JSON (nulo, NUL, texto inválido)."""

    def __init__(self, app: ASGIApp, teto: int = TAMANHO_MAXIMO_DO_CORPO) -> None:
        self.app = app
        #: O mesmo teto do limite de corpo das rotas comuns, em bytes.
        self.teto = teto

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        tem, campo = _nulo_na_url(scope)
        if tem:
            await resposta_de_entrada_invalida(TEXTO_COM_NULO, campo)(scope, receive, send)
            return
        if not _e_json(scope):
            await self.app(scope, receive, send)
            return

        try:
            lidas, situacao = await _ler_corpo(receive, self.teto)
        except CorpoGrandeDemais:
            await responder_grande_demais(send)
            return
        if situacao == "caiu":
            return
        if situacao == "completo":
            caminho = _caminho_com_nulo(b"".join(m.get("body", b"") for m in lidas))
            if caminho is not None:
                resposta = resposta_de_entrada_invalida(TEXTO_COM_NULO, ".".join(caminho) or None)
                await resposta(scope, receive, send)
                return

        fila = deque(lidas)

        async def receber() -> Message:
            return fila.popleft() if fila else await receive()

        await self.app(scope, receber, send)


async def _ler_corpo(receive: Receive, teto: int) -> tuple[list[Message], str]:
    """Lê o corpo até o teto comum (leitura, buffer, mensagens).

    Args:
        teto: bytes lidos antes de desistir de conferir; o do limite de corpo comum.

    Returns:
        As mensagens lidas e como parou: `completo`, `grande` (passou do teto) ou `caiu`.
    """
    lidas: list[Message] = []
    tamanho = 0
    while True:
        mensagem = await receive()
        lidas.append(mensagem)
        if mensagem["type"] != "http.request":
            return lidas, "caiu"
        if not mensagem.get("more_body", False):
            return lidas, "completo"
        tamanho += len(mensagem.get("body", b""))
        if tamanho > teto:
            return lidas, "grande"


def _caminho_com_nulo(corpo: bytes) -> tuple[str, ...] | None:
    if not _SUSPEITO.search(corpo):
        return None
    try:
        return campo_com_nulo(json.loads(corpo))
    except (ValueError, RecursionError):
        # JSON malformado ou fundo demais: quem responde é a validação da rota.
        return None
