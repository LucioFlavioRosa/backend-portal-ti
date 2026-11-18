"""O catálogo de `perguntas.json` na forma do domínio, com os motivos que a migration semeia."""

import json
from pathlib import Path

from app.dominio.perguntas import Dispensa, Pergunta, Variante

REFERENCIAS = Path(__file__).resolve().parents[1] / "docs/handoff/referencias"
_BRUTO = json.loads((REFERENCIAS / "perguntas.json").read_text("utf-8"))["perguntas"]
_VOCABULARIOS = json.loads((REFERENCIAS / "vocabularios.json").read_text("utf-8"))
_COBERTAS_NA_AUTOMACAO = {
    "i6": "coberta por “quem percebe a falha” (Camada 4)",
    "s7": "coberta por “com qual usuário o robô entra” (Camada 5)",
}


#: Os motivos que a 0020 semeia para a dispensa por quem construiu.
MOTIVO_POR_QUEM = {
    "ti": "construído pelo time de TI da Aegea",
    "area": "construído pela área de negócio",
    "livre": "software livre",
}


def _motivo_da_natureza(pergunta: str, codigo: str) -> str:
    """A regra de `naWhy` do protótipo, a mesma que gerou o seed."""
    if codigo == "automacao" and pergunta in _COBERTAS_NA_AUTOMACAO:
        return _COBERTAS_NA_AUTOMACAO[pergunta]
    if codigo == "modulo":
        return "módulo: herda da plataforma-pai"
    return _VOCABULARIOS["NAT"][codigo]["l"].lower()


def _dispensas(p: dict) -> tuple[Dispensa, ...]:
    itens = [
        Dispensa("natureza", c, _motivo_da_natureza(p["id"], c))
        for c in p["nao_se_aplica_a_naturezas"] or []
    ]
    itens += [
        Dispensa("gestao", c, _VOCABULARIOS["GESTAO"][c]["l"].lower())
        for c in p["nao_se_aplica_a_gestoes"] or []
    ]
    itens += [Dispensa("quem", c, MOTIVO_POR_QUEM[c]) for c in p["nao_se_aplica_a_quem"] or []]
    if p["id"] in _COBERTAS_NA_AUTOMACAO and not any(d.codigo == "automacao" for d in itens):
        itens.append(Dispensa("natureza", "automacao", _motivo_da_natureza(p["id"], "automacao")))
    return tuple(itens)


def _variantes(p: dict) -> tuple[Variante, ...]:
    variantes: dict[tuple[str, str], dict] = {}
    for por, campo, fonte in (
        ("gestao", "texto", p["texto_por_gestao"]),
        ("gestao", "dica", p["dica_por_gestao"]),
        ("natureza", "texto", p["texto_por_natureza"]),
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
        destino=p["destino"],
        restrita_a=tuple(p["restrita_a"] or ()),
        aceita_evidencia=p["aceita_evidencia"],
        rotulo_do_complemento=p["rotulo_do_complemento"],
    )
    for p in _BRUTO
)
POR_ID = {p.id: p for p in CATALOGO}
