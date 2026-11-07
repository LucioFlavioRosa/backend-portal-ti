"""H2 e H3: sugestões, lista completa e o vazio que não é erro."""

# ruff: noqa: F401, F811

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from tests import apoio_de_ativos as apoio
from tests.test_uma_base_so import (
    _ativo,
    _cache_limpo,
    _instalado,
    _tecnologia,
    area,
    cliente,
    csrf,
    sessao,
)


def test_h2_busca_por_nome_descricao_e_tecnologia(cliente, csrf, area):
    s = apoio.sufixo()
    a = _ativo(cliente, csrf, area, nome=f"Portal {s}", descricao="Faz o trabalho do portal")
    b = _ativo(cliente, csrf, area, descricao=f"Concilia os extratos {s}")
    t = _tecnologia(cliente, csrf)
    c = _instalado(cliente, csrf, area, t)
    def nomes(q, **k):
        r = cliente.get("/api/busca", params={"q": q, **k})
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["resultados"]]

    assert nomes(f"portal {s}") == [a["id"]]
    assert b["id"] in nomes(f"extratos {s}")
    assert c["id"] in nomes(t["produto"])


def test_h2_busca_ignora_acento_e_caixa(cliente, csrf, area):
    s = apoio.sufixo()
    a = _ativo(cliente, csrf, area, nome=f"Conciliação {s}")
    r = cliente.get("/api/busca", params={"q": f"CONCILIACAO {s}"}).json()
    assert [i["id"] for i in r["resultados"]] == [a["id"]]


def test_h2_quem_bate_no_nome_vem_antes_e_limite_corta(cliente, csrf, area):
    s = apoio.sufixo()
    na_descricao = _ativo(cliente, csrf, area, descricao=f"Fala de {s} aqui")
    no_nome = _ativo(cliente, csrf, area, nome=f"{s} sistema")
    r = cliente.get("/api/busca", params={"q": s}).json()
    assert [i["id"] for i in r["resultados"]] == [no_nome["id"], na_descricao["id"]]
    r = cliente.get("/api/busca", params={"q": s, "limite": 1}).json()
    assert r["total"] == 2
    assert len(r["resultados"]) == 1


def test_h3_sem_resultado_e_lista_vazia(cliente, csrf):
    r = cliente.get("/api/busca", params={"q": "nao-existe-isto-aqui"})
    assert r.status_code == 200
    assert r.json() == {"q": "nao-existe-isto-aqui", "total": 0, "resultados": []}
    assert cliente.get("/api/busca").json()["resultados"] == []


def test_h2_busca_por_responsavel(cliente, csrf, area, sessao):
    s = apoio.sufixo()
    tecnico = Pessoa(nome=f"Tecnica {s}", versao=1)
    negocio = Pessoa(nome=f"Negocio {s}", versao=1)
    sessao.add_all([tecnico, negocio])
    sessao.flush()
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).responsavel_tecnico_id = tecnico.id
    sessao.get(Ativo, b["id"]).responsavel_negocio_id = negocio.id
    sessao.flush()
    for q, esperado in ((tecnico.nome, a), (negocio.nome, b)):
        r = cliente.get("/api/busca", params={"q": q}).json()
        assert [i["id"] for i in r["resultados"]] == [esperado["id"]]


def test_busca_acha_o_descontinuado_e_respeita_a_torre(cliente, csrf, area, sessao):
    s = apoio.sufixo()
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, nome=f"Antigo {s}", torre_id=t1.id)
    sessao.get(Ativo, a["id"]).situacao = "desativado"
    sessao.flush()
    assert cliente.get("/api/busca", params={"q": s}).json()["total"] == 1
    r = cliente.get("/api/busca", params={"q": s, "torre": t2.id})
    assert r.json()["total"] == 0
    r = cliente.get("/api/busca", params={"q": s, "situacao": "ativos"})
    assert r.json()["total"] == 0
