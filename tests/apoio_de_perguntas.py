"""O catálogo de `perguntas.json` na forma do domínio, com os motivos que a migration semeia."""

import json
from pathlib import Path

from app.dominio.perguntas import Dispensa, Pergunta, Variante

REFERENCIAS = Path(__file__).resolve().parents[1] / "docs/handoff/referencias"
_BRUTO = json.loads((REFERENCIAS / "perguntas.json").read_text("utf-8"))["perguntas"]


def _dispensas(p: dict) -> tuple[Dispensa, ...]:
    motivo = {"modulo": "módulo: herda da plataforma-pai"}
    itens = [
        Dispensa("natureza", c, motivo.get(c, c)) for c in p["nao_se_aplica_a_naturezas"] or []
    ]
    itens += [Dispensa("gestao", c, c) for c in p["nao_se_aplica_a_gestoes"] or []]
    if p["id"] in {"i6", "s7"} and not any(d.codigo == "automacao" for d in itens):
        itens.append(Dispensa("natureza", "automacao", "coberta"))
    return tuple(itens)


def _variantes(p: dict) -> tuple[Variante, ...]:
    variantes: dict[tuple[str, str], dict] = {}
    for por, campo, fonte in (
        ("gestao", "texto", p["texto_por_gestao"]),
        ("gestao", "dica", p["dica_por_gestao"]),
        ("natureza", "dica", p["dica_por_natureza"]),
    ):
        for codigo, valor in (fonte or {}).items():
            variantes.setdefault((por, codigo), {})[campo] = valor
    return tuple(
        Variante(por, codigo, v.get("texto"), v.get("dica"))
        for (por, codigo), v in variantes.items()
    )


CATALOGO = tuple(
    Pergunta(
        id=p["id"],
        camada=p["camada"],
        secao=p["secao"],
        texto=p["texto"],
        nivel=p["nivel"],
        opcional_na_basica=bool(p["opcional_na_basica"]),
        tipo_resposta=p["tipo_resposta"],
        opcoes=tuple(p["opcoes"]) if p["opcoes"] else None,
        dica=p["dica"],
        so_para_naturezas=tuple(p["so_para_naturezas"] or ()),
        dispensas=_dispensas(p),
        variantes=_variantes(p),
    )
    for p in _BRUTO
)
POR_ID = {p.id: p for p in CATALOGO}
