"""Ajustes pós-teste no localhost, PR D: a lista de plataformas do registro (D6)."""

# ruff: noqa: F401, F811

from app.dominio.classificacao import em_ordem_de_plataforma, pode_ser_plataforma
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao

MODULO = {"campo": "nao", "dentro": "sim", "quemDentro": "mesmo"}
DADOS = {"campo": "nao", "dentro": "nao", "uso": "d"}
COMPONENTE = {"campo": "nao", "dentro": "nao", "uso": "b"}


def test_d6_modulo_extensao_painel_e_sem_natureza_nao_sao_plataforma():
    for natureza in ("modulo", "extensao", "dados", None):
        assert not pode_ser_plataforma(natureza)
    for natureza in ("componente", "produto_mercado", "desenvolvida", "automacao"):
        assert pode_ser_plataforma(natureza)


def test_d6_componentes_e_produtos_vem_primeiro():
    nomes = ["desenvolvida", "produto_mercado", "automacao", "componente"]
    assert em_ordem_de_plataforma(nomes, lambda n: n) == [
        "produto_mercado",
        "componente",
        "desenvolvida",
        "automacao",
    ]


def test_d6_a_api_filtra_antes_do_limite(cliente, sessao):
    """Revisão do Codex: com o filtro depois do limite, a plataforma certa sumia."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    marca = apoio.sufixo()
    pai = apoio.registrar(cliente, csrf, area, nome=f"Plat {marca} sistema")
    for i in range(3):
        apoio.registrar(
            cliente,
            csrf,
            area,
            nome=f"Plat {marca} modulo {i}",
            respostas_do_registro={**MODULO, "pai": pai["id"]},
        )
    apoio.registrar(
        cliente, csrf, area, nome=f"Plat {marca} painel", respostas_do_registro=DADOS, produto={}
    )
    comp = apoio.registrar(
        cliente,
        csrf,
        area,
        nome=f"Plat {marca} zcomponente",
        respostas_do_registro=COMPONENTE,
        produto={},
        modelo_gestao="ti",
        areas=[],
    )
    # Dois de seis: o produto de mercado e o componente, e não os módulos e o painel.
    r = cliente.get("/api/ativos", params={"q": f"Plat {marca}", "plataforma": True, "limite": 2})
    assert r.status_code == 200, r.text
    assert {a["id"] for a in r.json()} == {pai["id"], comp["id"]}
    todos = cliente.get("/api/ativos", params={"q": f"Plat {marca}", "plataforma": True}).json()
    assert {a["natureza"] for a in todos} <= {"componente", "produto_mercado"}