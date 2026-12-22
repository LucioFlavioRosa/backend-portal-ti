"""A limpeza periódica da importação bruta (prazo de 24 h, vencimento, agenda dentro do app).

O resultado guardado e o pedaço de linha de um envio parado não podem ficar além do prazo só
porque ninguém voltou ao portal (§15.8), nem os dados guardados de uma sugestão de identificador
além dos 30 dias (envio único, §15.2). Enquanto o app está no ar, `vencer` roda sozinho a
cada intervalo, numa transação própria: o erro de um pedido não desfaz a limpeza. Com duas
réplicas, as duas rodam; a trava (`skip_locked`) e o `delete` repetido não fazem mal.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.banco.sessao import obter_engine
from app.casos_de_uso import importar_varredura_bruta

#: De quanto em quanto tempo a limpeza roda: o prazo de 24 h passa no máximo isso.
INTERVALO_EM_SEGUNDOS = 5 * 60

_log = logging.getLogger(__name__)


def limpar_uma_vez(abrir: Callable[[], Session]) -> None:
    """Fecha o envio parado e apaga o resultado vencido, e grava (limpeza, vencimento)."""
    with abrir() as sessao:
        importar_varredura_bruta.vencer(sessao)
        sessao.commit()


async def limpar_sempre(abrir: Callable[[], Session], intervalo: float) -> None:
    """Roda a limpeza a cada `intervalo` segundos até o app parar (agenda, laço, periódico)."""
    while True:
        await asyncio.sleep(intervalo)
        try:
            await asyncio.to_thread(limpar_uma_vez, abrir)
        except Exception as erro:  # noqa: BLE001 - tenta de novo na volta seguinte
            # Só o tipo: a mensagem de um erro do banco pode trazer o valor de uma linha.
            _log.error("A limpeza da importação bruta falhou: %s", type(erro).__name__)


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI) -> AsyncIterator[None]:
    """Liga a limpeza quando o app sobe e a desliga quando ele para (lifespan)."""
    tarefa = asyncio.create_task(
        limpar_sempre(lambda: Session(obter_engine()), INTERVALO_EM_SEGUNDOS)
    )
    try:
        yield
    finally:
        tarefa.cancel()
        with suppress(asyncio.CancelledError):
            await tarefa
