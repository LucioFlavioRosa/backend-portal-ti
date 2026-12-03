"""K1: o que roda dentro de cada plataforma, e os riscos de cada item."""

# ruff: noqa: F401, F811

from dataclasses import replace
from uuid import UUID

from app.banco.tabelas_ativos import Ativo, Resposta
from app.dominio.plataformas import plataformas
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import AUTOMACAO, _provedor, _responder
from tests.test_uma_base_so import (
    TRIAGEM,
    _a,
    _ativo,
    _cache_limpo,
    area,
    cliente,
    csrf,
    sessao,
)


def _modulo_de(cliente, csrf, area, pai, quem="mesmo"):
    return apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=TRIAGEM,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": quem,
        },
    )


def _sem_responsavel_tecnico(sessao, *fichas) -> None:
    """Como os ativos antigos: quem registra hoje já nasce responsável técnico."""
    for f in fichas:
        sessao.get(Ativo, f["id"]).responsavel_tecnico_id = None
    sessao.flush()


def test_k1_plataforma_mostra_modulos_e_extensoes_no_pai_certo(cliente, csrf, area, sessao):
    pai = _ativo(cliente, csrf, area)
    outro = _ativo(cliente, csrf, area)
    m = _modulo_de(cliente, csrf, area, pai)
    e = _modulo_de(cliente, csrf, area, pai, "outro")
    c = _modulo_de(cliente, csrf, area, pai, "aegea")
    _sem_responsavel_tecnico(sessao, m, e, c)
    d = cliente.get("/api/tech-for-tech/plataformas").json()
    [p] = [x for x in d["plataformas"] if x["id"] == pai["id"]]
    grupos = {g["chave"]: [i["id"] for i in g["itens"]] for g in p["grupos"]}
    assert grupos == {"modulo": [m["id"]], "terceiro": [e["id"]], "custom": [c["id"]]}
    assert p["n_itens"] == 3
    assert outro["id"] not in [x["id"] for x in d["plataformas"]]
    assert d["n_com_risco"] == 3


def test_plataforma_mostra_os_riscos_do_item(cliente, csrf, area, sessao):
    pai = _ativo(cliente, csrf, area)
    e = _modulo_de(cliente, csrf, area, pai, "outro")
    _sem_responsavel_tecnico(sessao, e)
    # A e2 saiu da ficha no refinamento de campos (PR 2); a resposta antiga ainda vale aqui.
    sessao.add(Resposta(ativo_id=e["id"], pergunta_id="e2", valor="Não", origem="carga", versao=1))
    sessao.flush()
    d = cliente.get("/api/tech-for-tech/plataformas").json()
    item = d["plataformas"][0]["grupos"][0]["itens"][0]
    assert "não é testada a cada atualização" in item["riscos"]
    assert "sem responsável técnico" in item["riscos"]


def test_k1_automacao_aparece_na_plataforma_da_ferramenta(cliente, csrf, area):
    plataforma = _provedor(cliente, csrf, area, "Microsoft Power Platform")
    robo = _ativo(cliente, csrf, area, respostas_do_registro=AUTOMACAO)
    _responder(cliente, csrf, robo["id"], "a3", "Power Automate")
    d = cliente.get("/api/tech-for-tech/plataformas").json()
    [p] = [x for x in d["plataformas"] if x["id"] == plataforma["id"]]
    assert {g["chave"]: [i["id"] for i in g["itens"]] for g in p["grupos"]} == {
        "ferramenta": [robo["id"]]
    }


def test_k1_modulo_na_torre_filtrada_aparece_mesmo_com_o_pai_fora(cliente, csrf, area, sessao):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    pai = _ativo(cliente, csrf, area, torre_id=t1.id)
    m = apoio.registrar(
        cliente,
        csrf,
        area.id,
        torre_id=t2.id,
        triagem=["nao_sei"] * 4,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    d = cliente.get("/api/tech-for-tech/plataformas", params={"torre": t2.id}).json()
    assert [(p["id"], p["grupos"][0]["itens"][0]["id"]) for p in d["plataformas"]] == [
        (pai["id"], m["id"])
    ]
    d = cliente.get("/api/tech-for-tech/plataformas", params={"torre": t1.id}).json()
    assert d["plataformas"] == []


def test_item_com_a_plataforma_como_pai_e_como_ferramenta_conta_uma_vez():
    pai = replace(_a(), id=UUID(int=10), nome="Plataforma")
    robo = replace(_a(), id=UUID(int=11), nome="Robo", natureza="extensao", pai_id=pai.id)
    pai = replace(pai, usam_como_ferramenta=(robo.id,))
    [p] = plataformas([pai, robo], {pai.id: pai, robo.id: robo})
    assert p.n_itens == 1
