"""O painel de pendências por perfil: o superusuário vê tudo, o Owner só a carteira dele."""

from app.casos_de_uso.ler_telas import SEM_O_PAINEL
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

#: Os sinais da base inteira, que o Owner não vê.
DA_BASE_INTEIRA = {"funcoes_sem_sistema", "fila_classificacao"}


def _registrar_como_owner(http, csrf) -> dict:
    """O perfil Owner registra em nome próprio: o Owner vem da conta."""
    corpo = apoio.corpo_do_registro()
    corpo.pop("owner_id")
    r = http.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()


def _painel(http, csrf) -> dict:
    r = http.get("/api/inicio", headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def test_o_comum_nao_ve_o_painel_nem_as_fichas(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    for rota in ("/api/inicio", "/api/inicio/minhas-fichas"):
        r = cliente.get(rota, headers=csrf)
        assert r.status_code == 403, r.text
        assert r.json()["detalhe"] == SEM_O_PAINEL


def test_o_owner_ve_so_os_ativos_dele_e_o_superusuario_ve_todos(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario")
    apoio.registrar(cliente, csrf)
    csrf = apoio.entra_com_papel(cliente, sessao, "owner")
    meu = _registrar_como_owner(cliente, csrf)

    painel = _painel(cliente, csrf)
    assert painel["indicadores"][0]["valor"] == "1"
    assert not {s["chave"] for s in painel["sinais"]} & DA_BASE_INTEIRA
    assert {i for s in painel["sinais"] for i in s["ids"]} <= {meu["id"]}
    fichas = cliente.get("/api/inicio/minhas-fichas", headers=csrf).json()["fichas"]
    assert [(f["id"], f["papel"]) for f in fichas] == [(meu["id"], "Owner")]

    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario")
    todos = _painel(cliente, csrf)
    assert int(todos["indicadores"][0]["valor"]) >= 2
    assert "funcoes_sem_sistema" in {s["chave"] for s in todos["sinais"]}
