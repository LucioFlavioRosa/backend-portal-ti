"""CA-300: o 422 da regra violada diz o campo, e todas as faltas quando há mais de uma (C.2)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.erros import registrar_tratadores
from app.dominio.erros import Falta, RegraViolada


def _resposta_de(erro: RegraViolada) -> dict:
    app = FastAPI()
    registrar_tratadores(app)

    @app.get("/x")
    def _x() -> None:
        raise erro

    r = TestClient(app).get("/x")
    assert r.status_code == 422, r.text
    corpo = r.json()
    assert corpo.pop("referencia")
    return corpo


def test_ca300_regra_sem_campo_continua_so_com_o_detalhe():
    assert _resposta_de(RegraViolada("Escolha uma torre cadastrada.")) == {
        "detalhe": "Escolha uma torre cadastrada."
    }


def test_ca300_regra_com_campo_leva_o_campo():
    erro = RegraViolada("Escolha uma pessoa cadastrada.", campo="responsavel_tecnico")
    assert _resposta_de(erro) == {
        "detalhe": "Escolha uma pessoa cadastrada.",
        "campo": "responsavel_tecnico",
    }


def test_ca300_uma_falta_so_sai_como_detalhe_e_campo():
    erro = RegraViolada.das_faltas([Falta("familia", "Informe a família do produto.")])
    assert _resposta_de(erro) == {"detalhe": "Informe a família do produto.", "campo": "familia"}


def test_ca300_varias_faltas_saem_todas_na_ordem_com_a_primeira_no_detalhe():
    faltas = [
        Falta("familia", "Informe a família do produto ou marque Não sei."),
        Falta("torre", "Escolha a torre ou marque Não sei."),
    ]
    assert _resposta_de(RegraViolada.das_faltas(faltas)) == {
        "detalhe": "Informe a família do produto ou marque Não sei.",
        "campo": "familia",
        "faltas": [
            {"campo": "familia", "detalhe": "Informe a família do produto ou marque Não sei."},
            {"campo": "torre", "detalhe": "Escolha a torre ou marque Não sei."},
        ],
    }
