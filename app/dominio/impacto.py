"""Se este ativo parar, o que para junto (§7.3 das regras). Sem banco."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

PARA = "para"
DEGRADA = "degrada"
PARCIAL = "parcial"
#: Módulo e extensão rodam dentro do pai (`pai_id`): não há linha em `dependencia`, e sempre param.
DENTRO = "dentro"
_DERRUBAM = frozenset({"infra", "para", DENTRO})
_SEMPRE_DERRUBAM = frozenset({"infra", DENTRO})


@dataclass(frozen=True)
class Aresta:
    origem: str
    destino: str
    tipo: str
    grau: str | None = None
    #: Da varredura, ainda não confirmada: nunca derruba; entra só em `possiveis`.
    a_confirmar: bool = False
    #: O que a leitura quer devolver junto (nomes, observação). Não entra na regra.
    detalhe: object = field(default=None, compare=False)

    @property
    def grau_efetivo(self) -> str:
        """`infra` e `dentro` sempre derrubam; `para` respeita o que a pessoa declarou."""
        return PARA if self.tipo in _SEMPRE_DERRUBAM else (self.grau or PARA)


@dataclass(frozen=True)
class FuncaoDeclarada:
    funcao: str
    grau: str


@dataclass(frozen=True)
class Afetado:
    nivel: int
    grau: str
    via: tuple[Aresta, ...]


@dataclass(frozen=True)
class FuncaoAfetada:
    id: str
    estado: str
    por: tuple[str, ...]
    total: int
    declarada: bool = False


@dataclass(frozen=True)
class Simulacao:
    param: Mapping[str, Afetado]
    degradam: Mapping[str, Afetado]
    possiveis: Mapping[str, tuple[Aresta, ...]]
    funcoes: tuple[FuncaoAfetada, ...]


@dataclass
class _Caido:
    nivel: int
    grau: str
    via: list[Aresta]


def _derrubados(ativo: str, arestas: Sequence[Aresta]) -> dict[str, _Caido]:
    """Busca em largura. Ciclo não trava: cada ativo entra na fila no máximo duas vezes."""
    saem: dict[str, list[Aresta]] = {}
    for a in arestas:
        if a.tipo in _DERRUBAM and not a.a_confirmar:
            saem.setdefault(a.origem, []).append(a)

    caidos = {ativo: _Caido(0, PARA, [])}
    fila = deque([(ativo, 0)])
    while fila:
        atual, nivel = fila.popleft()
        for a in saem.get(atual, ()):
            grau = a.grau_efetivo
            ja = caidos.get(a.destino)
            if ja is None:
                caidos[a.destino] = _Caido(nivel + 1, grau, [a])
                if grau == PARA:
                    fila.append((a.destino, nivel + 1))
            elif ja.nivel == nivel + 1:
                ja.via.append(a)
                if grau == PARA and ja.grau != PARA:
                    ja.grau = PARA
                    fila.append((a.destino, nivel + 1))
    return caidos


def _funcoes(
    caidos: Mapping[str, _Caido],
    funcoes: Mapping[str, Iterable[str]],
    declaradas: Mapping[str, Iterable[FuncaoDeclarada]],
) -> tuple[FuncaoAfetada, ...]:
    pararam = {i for i, c in caidos.items() if c.grau == PARA}
    achadas: dict[str, FuncaoAfetada] = {}
    for funcao, ativos in funcoes.items():
        lista = tuple(ativos)
        atingidos = tuple(i for i in lista if i in caidos)
        if atingidos:
            estado = PARA if all(i in pararam for i in lista) else PARCIAL
            achadas[funcao] = FuncaoAfetada(funcao, estado, atingidos, len(lista))

    for ativo in caidos:
        for d in declaradas.get(ativo, ()):
            estado = DEGRADA if d.grau == DEGRADA else PARA
            ja = achadas.get(d.funcao)
            if ja is None:
                achadas[d.funcao] = FuncaoAfetada(d.funcao, estado, (ativo,), 0, True)
                continue
            achadas[d.funcao] = FuncaoAfetada(
                d.funcao,
                PARA if estado == PARA else ja.estado,
                ja.por if ativo in ja.por else (*ja.por, ativo),
                ja.total,
                True,
            )
    return tuple(achadas.values())


def simular(
    ativo: str,
    arestas: Sequence[Aresta],
    *,
    funcoes: Mapping[str, Iterable[str]] | None = None,
    declaradas: Mapping[str, Iterable[FuncaoDeclarada]] | None = None,
) -> Simulacao:
    caidos = _derrubados(ativo, arestas)
    possiveis: dict[str, list[Aresta]] = {}
    for a in arestas:
        origem = caidos.get(a.origem)
        talvez = a.tipo == "dados" or a.a_confirmar
        if talvez and origem and origem.grau == PARA and a.destino not in caidos:
            possiveis.setdefault(a.destino, []).append(a)

    def _afetados(grau: str) -> dict[str, Afetado]:
        return {
            i: Afetado(c.nivel, c.grau, tuple(c.via))
            for i, c in caidos.items()
            if i != ativo and c.grau == grau
        }

    return Simulacao(
        param=_afetados(PARA),
        degradam=_afetados(DEGRADA),
        possiveis={i: tuple(v) for i, v in possiveis.items()},
        funcoes=_funcoes(caidos, funcoes or {}, declaradas or {}),
    )
