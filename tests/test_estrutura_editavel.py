"""O organograma do Tech for Business se edita na página; só o líder é fixo.

Spec: `docs/superpowers/specs/2026-11-07-estrutura-editavel-design.md`.
"""

# ruff: noqa: F401, F811

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.casos_de_uso import manter_organizacao
from app.casos_de_uso.cache_de_leituras import invalidar_todos as limpar_cache_de_leituras
from app.configuracao import obter_configuracao
from app.dominio.organizacao import o_que_impede_remover
from app.esquemas.organizacao import Movimento
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_camada_1 import _cache_limpo, cliente, sessao


@pytest.fixture
def adm(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


def _org(cliente):
    return cliente.get("/api/organizacao").json()


def _torre(cliente, adm, nome=None, lider=None):
    r = cliente.post(
        "/api/organizacao/torres",
        json={"nome": nome or f"Área {apoio.sufixo()}", "lider": lider},
        headers=adm,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _n2(cliente, adm, torre_id, nome=None):
    r = cliente.post(
        "/api/organizacao/n2",
        json={"torre_id": torre_id, "nome": nome or f"Equipe {apoio.sufixo()}", "owner": None},
        headers=adm,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _bp(cliente, adm, nome=None, owner=None):
    """Cadastra um BP na torre dos BPs, marcando uma torre nova se nenhuma está marcada."""
    if not any(t["business_partners"] for t in _org(cliente)["torres"]):
        torre = _torre(cliente, adm)
        marcada = cliente.put(
            f"/api/organizacao/torres/{torre['id']}",
            json={**torre, "business_partners": True},
            headers=adm,
        )
        assert marcada.status_code == 200, marcada.text
    return cliente.post(
        "/api/organizacao/business-partners",
        json={"nome": nome or f"Negócio {apoio.sufixo()}", "owner": owner},
        headers=adm,
    )


def _ids_das_torres(cliente, ids):
    return [t["id"] for t in _org(cliente)["torres"] if t["id"] in ids]


# -- líder -----------------------------------------------------------------------------


def test_sem_lider_cadastrado_a_organizacao_diz_nulo(cliente, adm):
    assert _org(cliente)["lider"] is None


def test_o_lider_se_cadastra_e_edita_com_versao(cliente, adm):
    r = cliente.put(
        "/api/organizacao/lider",
        json={"nome": "Pessoa Líder", "cargo": "CTO / CIO", "versao": 0},
        headers=adm,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"nome": "Pessoa Líder", "cargo": "CTO / CIO", "versao": 1}

    velho = cliente.put(
        "/api/organizacao/lider", json={"nome": "Outra", "cargo": None, "versao": 0}, headers=adm
    )
    assert velho.status_code == 409

    r = cliente.put(
        "/api/organizacao/lider", json={"nome": "Outra", "cargo": None, "versao": 1}, headers=adm
    )
    assert r.json()["versao"] == 2
    assert _org(cliente)["lider"] == {"nome": "Outra", "cargo": None, "versao": 2}


# -- ordem -----------------------------------------------------------------------------


def test_area_nova_entra_no_fim_e_a_ordem_vale_mais_que_o_nome(cliente, adm):
    b = _torre(cliente, adm, nome=f"B {apoio.sufixo()}")
    a = _torre(cliente, adm, nome=f"A {apoio.sufixo()}")
    assert a["ordem"] > b["ordem"]
    assert _ids_das_torres(cliente, {a["id"], b["id"]}) == [b["id"], a["id"]]


def test_mover_troca_com_a_vizinha_e_na_ponta_nao_faz_nada(cliente, adm):
    t1, t2, t3 = (_torre(cliente, adm) for _ in range(3))
    ids = {t1["id"], t2["id"], t3["id"]}

    r = cliente.post(
        f"/api/organizacao/torres/{t3['id']}/mover", json={"direcao": "anterior"}, headers=adm
    )
    assert r.status_code == 200, r.text
    assert _ids_das_torres(cliente, ids) == [t1["id"], t3["id"], t2["id"]]

    ultima = [t for t in _org(cliente)["torres"] if not t["business_partners"]][-1]["id"]
    cliente.post(
        f"/api/organizacao/torres/{ultima}/mover", json={"direcao": "seguinte"}, headers=adm
    )
    assert [t for t in _org(cliente)["torres"] if not t["business_partners"]][-1]["id"] == ultima


def test_equipe_se_move_dentro_da_area(cliente, adm):
    t = _torre(cliente, adm)
    e1, e2 = _n2(cliente, adm, t["id"]), _n2(cliente, adm, t["id"])
    r = cliente.post(
        f"/api/organizacao/n2/{e1['id']}/mover", json={"direcao": "seguinte"}, headers=adm
    )
    assert r.status_code == 200, r.text
    [torre] = [x for x in _org(cliente)["torres"] if x["id"] == t["id"]]
    assert [x["id"] for x in torre["n2"]] == [e2["id"], e1["id"]]


# -- business partners -------------------------------------------------------------------


def test_os_bps_entram_na_torre_marcada_e_so_ha_uma(cliente, adm):
    a = _bp(cliente, adm, owner="Pessoa BP")
    b = _bp(cliente, adm)
    assert a.status_code == b.status_code == 201, a.text
    grupos = [t for t in _org(cliente)["torres"] if t["business_partners"]]
    assert len(grupos) == 1
    assert {x["id"] for x in grupos[0]["n2"]} == {a.json()["id"], b.json()["id"]}
    assert a.json()["owner"] == "Pessoa BP"


def test_a_torre_dos_bps_fica_por_ultimo_e_nao_se_move(cliente, adm):
    grupo_id = _bp(cliente, adm).json()["torre_id"]
    mover = cliente.post(
        f"/api/organizacao/torres/{grupo_id}/mover", json={"direcao": "anterior"}, headers=adm
    )
    assert mover.status_code == 422


# -- remover -----------------------------------------------------------------------------


def test_area_e_equipe_vazias_se_removem(cliente, adm):
    t = _torre(cliente, adm)
    e = _n2(cliente, adm, t["id"])
    assert cliente.delete(f"/api/organizacao/n2/{e['id']}", headers=adm).status_code == 204
    assert cliente.delete(f"/api/organizacao/torres/{t['id']}", headers=adm).status_code == 204
    assert t["id"] not in {x["id"] for x in _org(cliente)["torres"]}


def test_area_com_equipe_nao_se_remove(cliente, adm):
    t = _torre(cliente, adm)
    _n2(cliente, adm, t["id"])
    r = cliente.delete(f"/api/organizacao/torres/{t['id']}", headers=adm)
    assert r.status_code == 409
    assert "1 N2" in r.json()["detalhe"]


def test_caixa_com_sistema_desativado_nao_se_remove(cliente, sessao, adm):
    t = _torre(cliente, adm)
    e = _n2(cliente, adm, t["id"])
    ficha = apoio.registrar(cliente, adm, apoio.area(sessao).id, torre_id=t["id"], n2_id=e["id"])
    cliente.post(
        f"/api/ativos/{ficha['id']}/desativacao", json={"versao": ficha["versao"]}, headers=adm
    )

    r = cliente.delete(f"/api/organizacao/n2/{e['id']}", headers=adm)
    assert r.status_code == 409
    assert "1 sistema" in r.json()["detalhe"]
    r = cliente.delete(f"/api/organizacao/torres/{t['id']}", headers=adm)
    assert r.status_code == 409
    assert "1 sistema" in r.json()["detalhe"]


def test_area_com_acesso_concedido_nao_se_remove(cliente, sessao, adm):
    t = _torre(cliente, adm)
    u = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    sessao.execute(
        text("insert into usuario_escopo (usuario_id, dimensao, valor) values (:u, 'torre', :t)"),
        {"u": u.id, "t": t["id"]},
    )
    r = cliente.delete(f"/api/organizacao/torres/{t['id']}", headers=adm)
    assert r.status_code == 409
    assert "1 acesso" in r.json()["detalhe"]


def test_remover_o_que_nao_existe_e_404(cliente, adm):
    assert cliente.delete("/api/organizacao/torres/nao-existe", headers=adm).status_code == 404
    assert cliente.delete("/api/organizacao/n2/nao-existe", headers=adm).status_code == 404


def test_a_frase_diz_tudo_o_que_esta_ligado():
    assert o_que_impede_remover("Esta torre", sistemas=0, n2=0, acessos=0) is None
    assert o_que_impede_remover("Esta torre", sistemas=2, n2=1, acessos=1) == (
        "Esta torre tem 2 sistemas, 1 N2 e 1 acesso concedido. "
        "Mova ou remova o que está ligado antes de apagar."
    )


# -- a árvore do Tech for Business -------------------------------------------------------


def _arvore(cliente):
    return cliente.get("/api/tech-for-business").json()["arvore"]


def _areas_da_arvore(cliente):
    return [t["id"] for t in _arvore(cliente)["torres"] if t["id"] and not t["bp"]]


def test_a_arvore_traz_o_lider_a_ordem_e_os_bps_por_ultimo(cliente, adm):
    assert _arvore(cliente)["lider"] is None
    cliente.put(
        "/api/organizacao/lider",
        json={"nome": "Pessoa Líder", "cargo": "CTO", "versao": 0},
        headers=adm,
    )
    b, a = (
        _torre(cliente, adm, nome=f"B {apoio.sufixo()}"),
        _torre(cliente, adm, nome=f"A {apoio.sufixo()}"),
    )
    grupo = _bp(cliente, adm).json()["torre_id"]

    arvore = _arvore(cliente)
    assert arvore["lider"] == {"nome": "Pessoa Líder", "cargo": "CTO"}
    ids = [t["id"] for t in arvore["torres"]]
    assert ids.index(b["id"]) < ids.index(a["id"]) < ids.index(grupo)
    [bps] = [t for t in arvore["torres"] if t["id"] == grupo]
    [nome_cadastrado] = [t["nome"] for t in _org(cliente)["torres"] if t["id"] == grupo]
    # CA-416: a torre dos BPs não tem título fixo; as telas mostram o nome cadastrado.
    assert (bps["bp"], bps["titulo"], bps["torre"], len(bps["n2"])) == (
        True,
        "",
        nome_cadastrado,
        1,
    )


def test_a_estrutura_mudada_por_outra_replica_aparece_no_pedido_seguinte(cliente, sessao, adm):
    """Na mesma réplica, a escrita já limpa o cache. A outra só sabe pelo banco: pelo carimbo."""
    configuracao = configuracao_real().model_copy(update={"leituras_cache_segundos": 10.0})
    app.dependency_overrides[obter_configuracao] = lambda: configuracao
    limpar_cache_de_leituras()
    _torre(cliente, adm)
    _arvore(cliente)

    t = apoio.torre(sessao)
    t.ordem = 10**6
    sessao.flush()
    areas = _areas_da_arvore(cliente)
    assert areas[-1] == t.id

    manter_organizacao.mover_torre(sessao, t.id, Movimento(direcao="anterior"))
    assert _areas_da_arvore(cliente).index(t.id) == len(areas) - 2

    manter_organizacao.remover_torre(sessao, t.id)
    assert t.id not in _areas_da_arvore(cliente)


# -- permissão ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("metodo", "rota", "corpo"),
    [
        ("put", "/api/organizacao/lider", {"nome": "Alguém", "cargo": None, "versao": 0}),
        ("post", "/api/organizacao/business-partners", {"nome": "Negócio", "owner": None}),
        ("post", "/api/organizacao/torres/qualquer/mover", {"direcao": "anterior"}),
        ("post", "/api/organizacao/n2/qualquer/mover", {"direcao": "anterior"}),
        ("delete", "/api/organizacao/torres/qualquer", None),
        ("delete", "/api/organizacao/n2/qualquer", None),
        ("post", "/api/organizacao/lideres", {"torre_id": "qualquer", "nome": "Alguém"}),
        ("put", f"/api/organizacao/lideres/{uuid4()}", {"nome": "Alguém", "versao": 1}),
        ("post", f"/api/organizacao/lideres/{uuid4()}/mover", {"direcao": "anterior"}),
        ("delete", f"/api/organizacao/lideres/{uuid4()}", None),
        ("put", "/api/organizacao/torres/qualquer/lider", {"pessoa_id": None, "versao": 1}),
        (
            "put",
            "/api/organizacao/torres/qualquer",
            {"nome": "Torre X", "ativo": True, "versao": 1, "business_partners": True},
        ),
        ("get", "/api/organizacao/torres/qualquer/troca-da-torre-dos-bps", None),
    ],
)
def test_quem_nao_administra_a_organizacao_nao_edita_a_estrutura(
    cliente, sessao, metodo, rota, corpo
):
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    r = cliente.request(metodo.upper(), rota, json=corpo, headers=csrf)
    assert r.status_code == 403
    assert "administra_dicionarios" in r.json()["detalhe"]
    cliente.cookies.clear()
    assert cliente.request(metodo.upper(), rota, json=corpo).status_code == 401
