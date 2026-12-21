"""Detalhes da varredura com leitura/escrita (etapa 2): campo, filtro e CSV do modal.

CA-459 (o sentido chega à tela) e CA-462 (o CSV do conciliador continua aceito, sem sentido).
"""

# ruff: noqa: F401, F811

import csv
import io
from datetime import date

from app.banco.tabelas_ativos import DetalheDaVarredura
from tests.test_detalhes_da_varredura import _linhas_do_sistema, _rodar, pontas
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao


def _gravar(sessao, ativo_id, *objetos):
    for nome, sentido in objetos:
        sessao.add(
            DetalheDaVarredura(
                ativo_id=ativo_id,
                fonte="databricks",
                coletado_em=date(2026, 11, 4),
                ligacao="Sistema → Databricks",
                objeto="tabela",
                schema_pai="c.s",
                nome=nome,
                sentido=sentido,
            )
        )
    sessao.flush()


def _url(ativo_id, sufixo=""):
    return f"/api/ativos/{ativo_id}/detalhes-da-varredura/objetos{sufixo}"


def test_ca459_objeto_traz_o_sentido_e_filtra_por_ele(cliente, pontas, sessao):
    sistema, _ = pontas
    _gravar(
        sessao,
        sistema["id"],
        ("c.s.lida", "leitura"),
        ("c.s.escrita", "escrita"),
        ("c.s.as_duas", "leitura_e_escrita"),
        ("c.s.sem", None),
    )
    todos = cliente.get(_url(sistema["id"])).json()["itens"]
    assert {x["nome"]: x["sentido"] for x in todos} == {
        "c.s.lida": "leitura",
        "c.s.escrita": "escrita",
        "c.s.as_duas": "leitura_e_escrita",
        "c.s.sem": None,
    }
    so_leitura = cliente.get(_url(sistema["id"]), params={"sentido": "leitura"}).json()
    assert [x["nome"] for x in so_leitura["itens"]] == ["c.s.lida"]
    duas = cliente.get(
        _url(sistema["id"]), params={"sentido": ["leitura", "leitura_e_escrita"]}
    ).json()
    assert duas["total"] == 2
    ruim = cliente.get(_url(sistema["id"]), params={"sentido": "envia"})
    assert ruim.status_code == 422
    assert "sentido" in ruim.json()["detalhe"]


def test_ca459_csv_do_modal_traz_o_sentido_e_respeita_o_filtro(cliente, pontas, sessao):
    sistema, _ = pontas
    _gravar(sessao, sistema["id"], ("c.s.lida", "leitura"), ("c.s.escrita", "escrita"))
    r = cliente.get(_url(sistema["id"], ".csv"), params={"sentido": "escrita"})
    assert r.status_code == 200
    linhas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas[0][-1] == "sentido"
    assert [(x[3], x[-1]) for x in linhas[1:]] == [("c.s.escrita", "escrita")]


def test_ca462_csv_do_conciliador_continua_aceito_sem_sentido(cliente, pontas, sessao):
    sistema, plataforma = pontas
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    itens = cliente.get(_url(sistema["id"])).json()["itens"]
    assert itens and {x["sentido"] for x in itens} == {None}
