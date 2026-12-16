"""Ajustes pós-teste, A1: o que roda dentro de outro sistema para junto com ele (§7.3)."""

# ruff: noqa: F401, F811

from tests.test_heranca_do_principal import _dentro, _principal
from tests.test_uma_base_so import _ativo, _cache_limpo, _situacao, area, cliente, csrf, sessao


def _impacto(cliente, ativo_id):
    r = cliente.get(f"/api/impacto/{ativo_id}")
    assert r.status_code == 200, r.text
    return r.json()


def _familia(cliente, csrf, area):
    sap = _principal(cliente, csrf, area, "onprem")
    modulo = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(sap, "mesmo"))
    extensao = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(sap, "outro"))
    assert modulo["classificacao"]["natureza"] == "modulo"
    assert extensao["classificacao"]["natureza"] == "extensao"
    return sap, modulo, extensao


def test_simular_o_pai_lista_o_modulo_e_a_extensao(cliente, csrf, area):
    sap, modulo, extensao = _familia(cliente, csrf, area)
    r = _impacto(cliente, sap["id"])
    param = {x["id"]: x for x in r["param"]}
    assert set(param) >= {modulo["id"], extensao["id"]}
    via = param[modulo["id"]]["via"][0]
    assert (via["tipo"], via["origem_id"], via["destino_id"]) == ("dentro", sap["id"], modulo["id"])
    assert via["observacao"] == f"roda dentro de {sap['nome']}"
    assert via["editavel"] is False
    assert param[modulo["id"]]["nivel"] == 1


def test_simular_o_filho_nao_derruba_o_pai(cliente, csrf, area):
    sap, modulo, _ = _familia(cliente, csrf, area)
    assert sap["id"] not in {x["id"] for x in _impacto(cliente, modulo["id"])["param"]}


def test_filho_descontinuado_nao_para_junto(cliente, csrf, area, sessao):
    sap, modulo, extensao = _familia(cliente, csrf, area)
    _situacao(sessao, extensao, "desativado")
    ids = {x["id"] for x in _impacto(cliente, sap["id"])["param"]}
    assert modulo["id"] in ids and extensao["id"] not in ids


def test_a_ficha_mostra_quem_roda_dentro_nos_dois_lados(cliente, csrf, area):
    sap, modulo, _ = _familia(cliente, csrf, area)
    do_pai = cliente.get(f"/api/ativos/{sap['id']}").json()["dependencias"]
    assert modulo["id"] in {x["destino_id"] for x in do_pai["derruba"] if x["tipo"] == "dentro"}
    do_filho = cliente.get(f"/api/ativos/{modulo['id']}").json()["dependencias"]
    assert [x["origem_id"] for x in do_filho["depende_de"] if x["tipo"] == "dentro"] == [sap["id"]]


def test_rodar_dentro_nao_vira_resposta_das_dependencias(cliente, csrf, area):
    """A ligação vem do registro, não de quem respondeu: d1 a d4 não mudam por ela."""
    sap, _, _ = _familia(cliente, csrf, area)
    ficha = cliente.get(f"/api/ativos/{sap['id']}").json()
    # A d3 saiu da ficha com a 0042; a d1, que ficou, também não vem da ligação.
    perguntas = {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}
    assert "d3" not in perguntas
    assert not perguntas["d1"].get("resposta")


def test_ca370_o_que_roda_dentro_do_pai_entra_em_depende_de(cliente, csrf, area):
    sap, modulo, _ = _familia(cliente, csrf, area)
    itens = _impacto(cliente, modulo["id"])["depende_de"]
    assert [(x["id"], x["tipo"], x["sentido"]) for x in itens] == [(sap["id"], "dentro", "entra")]
    assert _impacto(cliente, sap["id"])["depende_de"] == []