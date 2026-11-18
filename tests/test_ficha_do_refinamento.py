"""A ficha do README de refinamento de campos, PR 6 (seção 7)."""

from app.dominio.perguntas import OPCAO_SO_NO_SAAS, ContextoDoAtivo, Pergunta, resolver
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

I6 = Pergunta(
    id="i6",
    camada=4,
    secao="operacao",
    texto="Como ele é monitorado?",
    nivel="intermediaria",
    opcional_na_basica=False,
    tipo_resposta="opcoes",
    tipo_dependencia=None,
    opcoes=("Ferramenta da Aegea", OPCAO_SO_NO_SAAS, "Não é monitorado"),
    dica=None,
    exemplo=None,
    so_para_naturezas=(),
    ordem=0,
    dispensas=(),
    variantes=(),
)


def test_a_opcao_do_saas_so_aparece_no_saas():
    assert OPCAO_SO_NO_SAAS in resolver(I6, ContextoDoAtivo(hospedagens=("saas",))).opcoes
    assert OPCAO_SO_NO_SAAS in resolver(I6, ContextoDoAtivo(hospedagens=("saas", "azure"))).opcoes
    assert OPCAO_SO_NO_SAAS not in resolver(I6, ContextoDoAtivo(hospedagens=("azure",))).opcoes


def test_responder_a_opcao_do_saas_fora_dele_e_recusado(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(
        cliente,
        csrf,
        apoio.area(sessao).id,
        hospedagens=["azure"],
        triagem=["sim", "sim", "sim", "nao"],
    )
    r = cliente.put(
        f"/api/ativos/{f['id']}/respostas/i6",
        json={"valor": OPCAO_SO_NO_SAAS, "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    assert r.status_code == 422, r.text


def test_a_ficha_traz_as_partes_e_a_plataforma(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    pai = apoio.registrar(cliente, csrf, area)
    modulo = apoio.registrar(
        cliente,
        csrf,
        area,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    f = cliente.get(f"/api/ativos/{pai['id']}").json()
    assert [(p["id"], p["nome"], p["natureza"]) for p in f["partes"]] == [
        (modulo["id"], modulo["nome"], "modulo")
    ]
    assert f["plataforma"] is None
    painel = apoio.registrar(
        cliente,
        csrf,
        area,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "d"},
        ferramenta_id=pai["id"],
        produto={},
    )
    assert painel["plataforma"] == {
        "id": pai["id"],
        "nome": pai["nome"],
        "natureza": "produto_mercado",
    }
