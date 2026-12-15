"""A ficha diz o que a tela precisa para abrir o campo certo (CA-339)."""

from __future__ import annotations

import pytest

from app.casos_de_uso import ler_ficha
from app.configuracao import obter_configuracao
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


@pytest.mark.parametrize(
    ("chave", "campo"),
    [
        ("o_que_faz", "descricao"),
        ("cmdb", "cmdb_codigo"),
        ("acesso_suporte", "acesso_suporte_url"),
        ("tecnologias", "tecnologias_texto"),
        ("familia", "familia"),
    ],
)
def test_ca339_o_campo_da_api_da_chave_que_tem_outro_nome(chave, campo):
    assert ler_ficha.campo_da_api_da_pendencia(chave) == campo


def test_ca339_a_pendencia_de_tecnologias_aponta_para_o_campo_da_api(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    monkeypatch,
):
    """Só `tecnologias` vira pendência de campo com nome diferente: os outros três da lista
    (descrição, CMDB, link) são opcionais quando vazios e nunca entram na lista."""
    configuracao = obter_configuracao().model_copy(update={"tecnologias_na_completude": True})
    monkeypatch.setattr(ler_ficha, "obter_configuracao", lambda: configuracao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao)
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    campos = {p["chave"]: p["campo"] for p in ficha["pendencias"] if p["tipo"] == "campo"}

    assert campos["tecnologias"] == "tecnologias_texto"
    assert campos["familia"] == "familia"
    assert all(
        campo == ler_ficha.campo_da_api_da_pendencia(chave) for chave, campo in campos.items()
    )
    assert len(campos) >= 4


def test_ca339_sem_marca_a_lista_vem_vazia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    assert ficha["campos_nao_sei"] == []
