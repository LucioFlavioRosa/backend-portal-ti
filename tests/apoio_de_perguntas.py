"""O catálogo de `perguntas.json` na forma do domínio, com os motivos que a migration semeia."""

import json
from dataclasses import replace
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


#: Destinos do catálogo antes da 0042: as perguntas que a ficha fazia e as restritas.
FICHA_ANTES_DA_0042 = frozenset(
    {"d2", "d3", "d5", "a2", "t1", "b2", "o1", "o4", "o5", "c1", "m2", "e1", "p1", "p2", "o8"}
    | {"i11", "i4", "i5", "i6", "a6", "a7", "s1", "s2", "s3", "a4", "s7", "s9"}
)
RESTRITAS_ANTES_DA_0042 = frozenset({"d4", "t2", "o9", "o10", "c3", "e3", "i9", "s6", "s8"})


def _destino_antes_da_0042(p: Pergunta) -> str:
    if p.id in FICHA_ANTES_DA_0042:
        return "ficha"
    if p.id in RESTRITAS_ANTES_DA_0042:
        return "restrita"
    return p.destino


#: O catálogo com os destinos de antes da 0042, para testar mecanismos sem banco.
CATALOGO_ANTES_DA_0042 = tuple(replace(p, destino=_destino_antes_da_0042(p)) for p in CATALOGO)
POR_ID_ANTES_DA_0042 = {p.id: p for p in CATALOGO_ANTES_DA_0042}


def restaurar_catalogo_antes_da_0042(sessao) -> None:
    """Devolve à ficha e à restrição as perguntas que a 0042 retirou, só na transação do teste.

    Para testar um mecanismo (responder, evidência, restrição, derivado, varredura) com as
    perguntas que ele usava, sem depender de quais o produto mantém na ficha. A obrigatoriedade
    não volta: ela segue `PERGUNTAS_DO_REGISTRO`.
    """
    from sqlalchemy import text

    sessao.execute(
        text("update pergunta set destino = 'ficha' where id = any(:ids)"),
        {"ids": sorted(FICHA_ANTES_DA_0042)},
    )
    sessao.execute(
        text("update pergunta set destino = 'restrita' where id = any(:ids)"),
        {"ids": sorted(RESTRITAS_ANTES_DA_0042)},
    )
    sessao.flush()
