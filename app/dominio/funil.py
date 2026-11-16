"""Quais naturezas ainda são possíveis a cada resposta (§2.3 das regras). Sem banco."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from app.dominio.classificacao import (
    CAMPO_DE_OPERACAO,
    RespostasDoRegistro,
    classificar,
    pede_produto_digital,
    respostas_desconhecidas,
)

#: A ordem em que a tela mostra as naturezas.
NATUREZAS = (
    "produto_mercado",
    "modulo",
    "extensao",
    "desenvolvida",
    "automacao",
    "automacao_to",
    "dados",
    "componente",
)

_DOMINIO = {
    "quem": ("fornecedor", "ti", "fabrica", "area", "livre"),
    "dentro": ("nao", "sim"),
    "quem_dentro": ("mesmo", "outro", "aegea"),
    "campo": ("nao", "usa", "sinais", "supervisorio"),
    "uso": ("e", "f", "d", "a", "b", "c", "g"),
}


@dataclass(frozen=True)
class Descartadas:
    pergunta: str
    valor: str
    naturezas: tuple[str, ...]


@dataclass(frozen=True)
class ResultadoDoFunil:
    possiveis: tuple[str, ...]
    total: int = len(NATUREZAS)
    natureza: str | None = None
    porque: str | None = None
    falta: str | None = None
    confirmar: str | None = None
    #: Todas as respostas "não sei", na ordem da tela; `confirmar` é só a primeira pela regra.
    desconhecidas: tuple[str, ...] = ()
    descartadas_pela_ultima: Descartadas | None = None
    pede_produto_digital: bool = True


def _valores(r: RespostasDoRegistro, pergunta: str) -> tuple[str, ...]:
    """Sem resposta ou com "não sei", todos os valores do domínio ainda valem."""
    valor = getattr(r, pergunta)
    return (valor,) if valor and valor != "ns" else _DOMINIO[pergunta]


def possiveis(
    r: RespostasDoRegistro, *, pai_e_desenvolvida: bool | None = None
) -> frozenset[str]:
    """Aplica a regra a todas as combinações do que ainda não foi respondido.

    `pai_e_desenvolvida` nulo é pai ainda desconhecido: tenta um desenvolvido e um de mercado.
    """
    achadas: set[str] = set()
    for quem, dentro, campo in product(
        _valores(r, "quem"), _valores(r, "dentro"), _valores(r, "campo")
    ):
        operacao = campo in CAMPO_DE_OPERACAO
        roda_dentro = dentro == "sim" and not operacao
        quems_dentro = _valores(r, "quem_dentro") if roda_dentro else (None,)
        usos = (None,) if dentro == "sim" or operacao else _valores(r, "uso")
        pais = (
            ((True, False) if pai_e_desenvolvida is None else (pai_e_desenvolvida,))
            if roda_dentro
            else (False,)
        )
        for quem_dentro, uso, pai_desenvolvido in product(quems_dentro, usos, pais):
            caso = RespostasDoRegistro(
                campo=campo,
                dentro=dentro,
                pai="?" if roda_dentro else None,
                quem_dentro=quem_dentro,
                uso=uso,
                quem=quem,
            )
            natureza = classificar(caso, pai_e_desenvolvida=pai_desenvolvido).natureza
            if natureza:
                achadas.add(natureza)
    return frozenset(achadas)


def _em_ordem(naturezas: frozenset[str]) -> tuple[str, ...]:
    return tuple(n for n in NATUREZAS if n in naturezas)


def avaliar(
    r: RespostasDoRegistro,
    *,
    pai_e_desenvolvida: bool | None = None,
    antes: RespostasDoRegistro | None = None,
    ultima: str | None = None,
) -> ResultadoDoFunil:
    """O que `POST /api/registro/funil` devolve, para o front não duplicar a regra."""
    agora = possiveis(r, pai_e_desenvolvida=pai_e_desenvolvida)
    c = classificar(r, pai_e_desenvolvida=bool(pai_e_desenvolvida))

    descartadas = None
    if antes is not None and ultima:
        cortadas = possiveis(antes, pai_e_desenvolvida=pai_e_desenvolvida) - agora
        valor = getattr(r, ultima)
        if cortadas and valor is not None:
            descartadas = Descartadas(ultima, valor, _em_ordem(cortadas))

    return ResultadoDoFunil(
        possiveis=_em_ordem(agora),
        natureza=c.natureza,
        porque=c.porque,
        falta=c.falta,
        confirmar=c.confirmar,
        desconhecidas=respostas_desconhecidas(r),
        descartadas_pela_ultima=descartadas,
        pede_produto_digital=pede_produto_digital(c.natureza),
    )
