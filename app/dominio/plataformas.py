"""§13.4: o que roda dentro de cada plataforma, e os riscos de cada item."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from app.dominio.inventario import AtivoNaBase

GRUPOS = (
    ("modulo", "Módulos do fabricante"),
    ("terceiro", "Extensões de outros fornecedores"),
    ("custom", "Customizações da Aegea"),
    ("parte", "Partes da solução"),
    ("ferramenta", "Robôs e apps construídos nela"),
)
SUBTIPO_DA_AEGEA = "aegea"
LICENCIADO_SEM_USO = "Licenciado, sem uso"
NINGUEM_DEFINIDO = "Ninguém definido"
NAO_TESTADA = ("Não", "Às vezes")


def riscos(a: AtivoNaBase) -> tuple[str, ...]:
    achados = []
    if a.natureza == "extensao":
        if str(a.respostas.get("e2") or "").startswith(NAO_TESTADA):
            achados.append("não é testada a cada atualização")
        if a.respostas.get("e1") == NINGUEM_DEFINIDO:
            achados.append("ninguém corrige se a atualização quebrar")
    if a.natureza == "modulo" and a.respostas.get("m2") == LICENCIADO_SEM_USO:
        achados.append("licenciado e sem uso")
    if a.sem_responsavel:
        achados.append("sem responsável técnico")
    return tuple(achados)


def grupo_do_item(a: AtivoNaBase) -> str:
    if a.parte_de_id:
        return "parte"
    if a.natureza == "modulo":
        return "modulo"
    return "custom" if a.subtipo == SUBTIPO_DA_AEGEA else "terceiro"


@dataclass
class Plataforma:
    pai: AtivoNaBase
    grupos: dict[str, list[AtivoNaBase]] = field(
        default_factory=lambda: {chave: [] for chave, _ in GRUPOS}
    )

    @property
    def n_itens(self) -> int:
        return sum(len(lista) for lista in self.grupos.values())


def plataformas(
    visiveis: Sequence[AtivoNaBase], todos_por_id: Mapping[UUID, AtivoNaBase]
) -> list[Plataforma]:
    """O pai pode estar fora do recorte: o item é que precisa estar nele."""
    achadas: dict[UUID, Plataforma] = {}

    def da(pai: AtivoNaBase) -> Plataforma:
        return achadas.setdefault(pai.id, Plataforma(pai))

    for a in visiveis:
        pai = todos_por_id.get(a.pai_id or a.parte_de_id) if (a.pai_id or a.parte_de_id) else None
        if pai is not None:
            da(pai).grupos[grupo_do_item(a)].append(a)
    visiveis_por_id = {a.id: a for a in visiveis}
    for ferramenta in todos_por_id.values():
        for uso in ferramenta.usam_como_ferramenta:
            robo = visiveis_por_id.get(uso)
            if robo is None:
                continue
            p = da(ferramenta)
            # Já entrou pelo pai: o item aparece e conta uma vez só.
            if not any(robo in lista for lista in p.grupos.values()):
                p.grupos["ferramenta"].append(robo)
    for p in achadas.values():
        for lista in p.grupos.values():
            lista.sort(key=lambda x: x.nome)
    return sorted(achadas.values(), key=lambda p: (-p.n_itens, p.pai.nome))
