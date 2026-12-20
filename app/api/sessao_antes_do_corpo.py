"""Rota que recebe arquivo confere a sessão antes de ler o corpo.

O FastAPI lê o multipart inteiro, e o grava em disco, antes de resolver `UsuarioLogado`.
Sem esta conferência, um pedido anônimo de até 501 MiB ocupava disco e uma vaga da fila de
arquivos até o fim do envio, e só então recebia o 401 (auditoria de segurança de 25/11/2026).

Aqui só se confere o que não precisa de banco: o cookie assinado e o token anti-CSRF. Se a
conta foi desativada ou não tem papel, quem recusa continua sendo a dependência da rota.

A configuração é a mesma que as rotas usam, inclusive a trocada nos testes por
`dependency_overrides`: um segredo diferente aqui recusaria a sessão que a rota aceita.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from uuid import uuid4

from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.dependencias import CABECALHO_CSRF, METODOS_SEGUROS
from app.configuracao import Configuracao, obter_configuracao
from app.dominio.erros import NaoAutorizado, SessaoAusente
from app.seguranca import sessao_assinada

#: As rotas que recebem arquivo. As mesmas de `protecao_http._CAMINHOS_DE_UPLOAD`.
ENVIOS = re.compile(
    r"^/api/(ativos/[^/]+/(evidencias|documentacao/arquivo)|importacoes-da-varredura(/[^/]+/aplicacao)?"
    r"|ativos/planilha(/simulacao|/[^/]+/aplicacao)|inventario-ia/importacoes"
    r"|importacoes-da-varredura/brutas/[^/]+/arquivos/[^/]+/partes/[^/]+)$"
)

#: Quanto o envio pode ficar parado entre dois pedaços. Parado mais que isso, o pedido é
#: tratado como desconexão e a vaga da fila volta. Envio legítimo, mesmo lento, manda
#: pedaço muito antes disso.
ESPERA_ENTRE_PEDACOS = 60.0

_CSRF_INVALIDO = "Token de verificação ausente ou inválido. Recarregue a página."


class SessaoAntesDoCorpoMiddleware:
    def __init__(self, app: ASGIApp, *, espera_entre_pedacos: float = ESPERA_ENTRE_PEDACOS) -> None:
        self.app = app
        self.espera_entre_pedacos = espera_entre_pedacos

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] in METODOS_SEGUROS
            or not ENVIOS.match(scope.get("path", ""))
        ):
            await self.app(scope, receive, send)
            return

        configuracao = _configuracao_do_app(scope)
        if not configuracao.auth_mock:
            recusa = _recusa(scope, configuracao)
            if recusa is not None:
                await _responder(send, *recusa)
                return

        await self.app(scope, _com_prazo(receive, self.espera_entre_pedacos), send)


def _configuracao_do_app(scope: Scope) -> Configuracao:
    app = scope.get("app")
    sobrescritas = getattr(app, "dependency_overrides", {}) or {}
    return sobrescritas.get(obter_configuracao, obter_configuracao)()


def _recusa(scope: Scope, configuracao: Configuracao) -> tuple[int, str] | None:
    # O PRIMEIRO de cada nome, como `Request.headers.get` na dependência da rota: com o
    # último, um cabeçalho repetido passava aqui e só caía depois do corpo lido (Codex).
    cabecalhos: dict[str, str] = {}
    for nome, valor in scope.get("headers", []):
        cabecalhos.setdefault(nome.decode("latin-1").lower(), valor.decode("latin-1"))
    cookies = cookie_parser(cabecalhos.get("cookie", ""))
    try:
        atual = sessao_assinada.ler(
            cookies.get(sessao_assinada.NOME_DO_COOKIE), configuracao.sessao_secreta
        )
    except sessao_assinada.SessaoInvalida:
        return 401, SessaoAusente().publica(externo=True)
    enviado = cabecalhos.get(CABECALHO_CSRF.lower(), "")
    if not enviado or not secrets.compare_digest(enviado, atual.csrf):
        return 403, NaoAutorizado(_CSRF_INVALIDO, sobre_o_pedido=True).publica(externo=True)
    return None


def _com_prazo(receive: Receive, espera: float) -> Receive:
    async def receber() -> Message:
        try:
            return await asyncio.wait_for(receive(), espera)
        except TimeoutError:
            return {"type": "http.disconnect"}

    return receber


async def _responder(send: Send, status: int, detalhe: str) -> None:
    corpo = json.dumps(
        {"detalhe": detalhe, "referencia": uuid4().hex[:8]}, ensure_ascii=False
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(corpo)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": corpo})
