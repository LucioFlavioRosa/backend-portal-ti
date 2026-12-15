"""A ficha diz o que a tela precisa para abrir o campo certo (CA-339)."""

from __future__ import annotations

from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def test_ca339_a_ficha_traz_as_marcas_e_o_campo_de_cada_pendencia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(campos_nao_sei=["familia", "funcoes"])
    corpo.pop("familia")
    corpo.pop("funcoes")

    ficha = cliente.post("/api/ativos", json=corpo, headers=csrf).json()

    assert ficha["campos_nao_sei"] == ["familia", "funcoes"]
    por_chave = {p["chave"]: p for p in ficha["pendencias"]}
    assert por_chave["familia"]["campo"] == "familia"
    assert por_chave["funcoes"]["campo"] == "funcoes"
    # O nome da chave da Camada 1 não é o do campo da API em quatro casos.
    assert por_chave["familia"]["tipo"] == "campo"
    perguntas = [p for p in ficha["pendencias"] if p["tipo"] == "pergunta"]
    assert perguntas and all(p["campo"] == p["chave"] for p in perguntas)


def test_ca339_o_campo_da_api_da_chave_que_tem_outro_nome(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao)
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    campos = {p["chave"]: p["campo"] for p in ficha["pendencias"] if p["tipo"] == "campo"}
    esperados = {
        "o_que_faz": "descricao",
        "cmdb": "cmdb_codigo",
        "acesso_suporte": "acesso_suporte_url",
        "tecnologias": "tecnologias_texto",
    }
    for chave, campo in esperados.items():
        if chave in campos:
            assert campos[chave] == campo
    assert all(campos.values())


def test_ca339_sem_marca_a_lista_vem_vazia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    assert ficha["campos_nao_sei"] == []
