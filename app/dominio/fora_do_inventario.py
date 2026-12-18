"""Os sistemas fora do inventário citados nas ligações declaradas, agrupados por nome."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from app.dominio.nome_do_ativo import nome_normalizado


@dataclass(frozen=True)
class Citacao:
    """Uma ligação declarada de um ativo com um sistema fora do inventário (texto digitado)."""

    ativo_id: UUID
    nome: str
    #: `recebe` ou `envia`, do ponto de vista do ativo; nulo nas ligações antigas.
    sentido: str | None


@dataclass(frozen=True)
class SistemaCitado:
    """Um sistema fora do inventário e os ativos que o citam (sombra, não registrado, externo).

    Attributes:
        chave: o nome normalizado, a mesma regra do nome duplicado do registro.
        nome: a grafia citada por mais ativos; no empate, a primeira em ordem alfabética.
        sentidos: de cada ativo que cita, os sentidos distintos em ordem alfabética.
    """

    chave: str
    nome: str
    sentidos: dict[UUID, tuple[str, ...]]

    @property
    def n_ativos(self) -> int:
        """Diz quantos ativos distintos citam o sistema."""
        return len(self.sentidos)


def agrupar_citacoes(
    citacoes: Iterable[Citacao], *, registrados: set[str]
) -> list[SistemaCitado]:
    """Agrupa as citações por nome normalizado (sistema não registrado, sombra, ligação externa).

    O mesmo ativo citando o mesmo sistema várias vezes conta uma vez.

    Args:
        citacoes: as ligações declaradas por pessoas; as sugestões da varredura já ficaram fora.
        registrados: os nomes normalizados dos ativos do inventário; quem bate sai da lista.
    Returns:
        Os sistemas, mais citados primeiro e, no empate, pelo nome.
    """
    sentidos: dict[str, dict[UUID, set[str]]] = defaultdict(lambda: defaultdict(set))
    grafias: dict[str, set[tuple[str, UUID]]] = defaultdict(set)
    for c in citacoes:
        chave = nome_normalizado(c.nome)
        if not chave or chave in registrados:
            continue
        sentidos[chave][c.ativo_id].update([c.sentido] if c.sentido else [])
        grafias[chave].add((c.nome, c.ativo_id))

    sistemas = [
        SistemaCitado(
            chave=chave,
            nome=_grafia_mais_citada(grafias[chave]),
            sentidos={a: tuple(sorted(s)) for a, s in por_ativo.items()},
        )
        for chave, por_ativo in sentidos.items()
    ]
    return sorted(sistemas, key=lambda s: (-s.n_ativos, *ordem_do_nome(s.nome)))


def ordem_do_nome(nome: str) -> tuple[str, str]:
    """Diz a chave da ordem alfabética do nome (ordenar, sem caixa, desempate pela grafia)."""
    return nome.casefold(), nome


def _grafia_mais_citada(citadas: set[tuple[str, UUID]]) -> str:
    vezes = Counter(nome for nome, _ in citadas)
    return min(vezes, key=lambda nome: (-vezes[nome], *ordem_do_nome(nome)))
