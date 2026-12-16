"""As telas em memória por alguns segundos. Sem isto, 1 vCPU serve 4 pedidos por segundo (§12).

Montar a base custa ~300 ms de CPU e o pico pede 67 pedidos por segundo; as telas são as mesmas
para quem lê. Cada tela vive dentro da fotografia da base de que saiu, então nenhuma tela guardada
é mais velha do que a base.

Uma escrita marca a fotografia como velha, mas a próxima só sai depois do `piso`: com gente
preenchendo ficha no pico, remontar a cada escrita tomaria a CPU inteira. Enquanto uma remonta,
os outros pedidos recebem a anterior em vez de enfileirar.

O que se paga: depois de salvar, as telas atrasam até o `piso` nesta réplica e até o `ttl` na
outra. A ficha não passa por aqui e mostra sempre a escrita. A edição da estrutura (torre, N2,
líder) não atrasa: a estrutura vai na fotografia, e a estrutura nova força outra (CA-407).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import Any

from app.dominio.inventario import AtivoNaBase, BaseDoInventario, EstruturaDaBase

#: `torre` e `situacao` são livres na URL, e a chave vem delas: o teto limita a memória.
TETO_DE_TELAS = 128
PISO_ENTRE_REMONTAGENS = 3.0


class Fotografia:
    def __init__(self, base: Sequence[AtivoNaBase], montada_em: float, geracao: int) -> None:
        self.base = base
        self.montada_em = montada_em
        self.geracao = geracao
        self._telas: dict[Hashable, Any] = {}
        self._travas: dict[Hashable, threading.Lock] = {}
        self._trava = threading.Lock()

    @property
    def estrutura(self) -> EstruturaDaBase | None:
        """Diz a estrutura lida com os ativos desta fotografia (torres, N2, líderes)."""
        return self.base.estrutura if isinstance(self.base, BaseDoInventario) else None

    def tela(self, chave: Hashable, montar: Callable[[], Any]) -> Any:
        with self._trava:
            if chave in self._telas:
                return self._telas[chave]
            if chave not in self._travas and len(self._travas) >= TETO_DE_TELAS:
                trava = None
            else:
                trava = self._travas.setdefault(chave, threading.Lock())
        if trava is None:
            return montar()
        with trava:
            with self._trava:
                if chave in self._telas:
                    return self._telas[chave]
            valor = montar()
            with self._trava:
                if len(self._telas) < TETO_DE_TELAS:
                    self._telas[chave] = valor
            return valor


@dataclass(frozen=True)
class _Pedido:
    """Guarda quando o pedido leu a estrutura e o que leu (pedido, impressão, atraso)."""

    lido_em: float
    estrutura: EstruturaDaBase | None

    def serve(self, foto: Fotografia) -> bool:
        """Diz se a fotografia serve ao pedido: a mesma estrutura, ou montada depois de lê-la."""
        return foto.estrutura == self.estrutura or foto.montada_em > self.lido_em


class CacheDeLeituras:
    def __init__(
        self,
        ttl_segundos: float,
        piso_segundos: float = PISO_ENTRE_REMONTAGENS,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_segundos
        self._piso = piso_segundos
        self._relogio = relogio
        self._trava = threading.Lock()
        self._remontando = threading.Lock()
        self._foto: Fotografia | None = None
        self._geracao = 0

    @property
    def ligado(self) -> bool:
        return self._ttl > 0

    def invalidar(self) -> None:
        with self._trava:
            self._geracao += 1

    def _vale(self, foto: Fotografia, geracao: int, pedido: _Pedido) -> bool:
        if not pedido.serve(foto):
            return False
        idade = self._relogio() - foto.montada_em
        return idade < self._piso or (foto.geracao == geracao and idade < self._ttl)

    def _atual(self) -> tuple[Fotografia | None, int]:
        with self._trava:
            return self._foto, self._geracao

    def fotografia(
        self,
        carregar: Callable[[], Sequence[AtivoNaBase]],
        ler_estrutura: Callable[[], EstruturaDaBase | None] = lambda: None,
    ) -> Fotografia:
        """Devolve a fotografia da base que ainda vale, ou monta outra (cache, piso, estrutura).

        A estrutura mudada vence o piso e o TTL, também na réplica que não recebeu a escrita. A
        fotografia montada depois que o pedido leu a estrutura serve a ele, mesmo diferente: o
        pedido atrasado não troca a fotografia nova por outra.

        Args:
            carregar: monta a base do inventário, com a estrutura lida no mesmo instante.
            ler_estrutura: lê a estrutura de agora e solta a conexão antes de esperar a trava.
        """
        if not self.ligado:
            return Fotografia(carregar(), self._relogio(), 0)
        pedido = _Pedido(self._relogio(), ler_estrutura())
        foto, geracao = self._atual()
        if foto is not None and pedido.serve(foto):
            if self._vale(foto, geracao, pedido) or not self._remontando.acquire(blocking=False):
                return foto
        else:
            self._remontando.acquire()
        try:
            foto, geracao = self._atual()
            # Quem esperou a trava pode encontrar pronto o que ia montar.
            if foto is not None and self._vale(foto, geracao, pedido):
                return foto
            # A hora e a geração são de ANTES de ler: escrita durante a leitura deixa a foto velha.
            montada_em = self._relogio()
            nova = Fotografia(carregar(), montada_em, geracao)
            with self._trava:
                self._foto = nova
            return nova
        finally:
            self._remontando.release()


_registro: dict[tuple[float, float], CacheDeLeituras] = {}
_trava_do_registro = threading.Lock()


def cache_para(
    ttl_segundos: float, piso_segundos: float = PISO_ENTRE_REMONTAGENS
) -> CacheDeLeituras:
    with _trava_do_registro:
        chave = (ttl_segundos, piso_segundos)
        if chave not in _registro:
            _registro[chave] = CacheDeLeituras(ttl_segundos, piso_segundos)
        return _registro[chave]


def invalidar_todos() -> None:
    with _trava_do_registro:
        caches = list(_registro.values())
    for cache in caches:
        cache.invalidar()
