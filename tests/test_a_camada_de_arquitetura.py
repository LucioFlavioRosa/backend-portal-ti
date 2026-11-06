"""A2: toda classificação concluída tem uma camada válida."""

import pytest

from app.dominio.classificacao import RespostasDoRegistro, camada_de, classificar
from tests.test_a_natureza_sai_das_respostas import combinacoes

VALIDAS = {"front", "app", "integ", "dados", "to", "infra", "seg"}


def test_toda_classificacao_concluida_tem_camada_valida():
    for respostas, pai_desenvolvido in combinacoes():
        c = classificar(respostas, pai_e_desenvolvida=pai_desenvolvido)
        if c.natureza:
            assert camada_de(c, respostas.uso, camada_do_pai="app") in VALIDAS, respostas


@pytest.mark.parametrize(
    ("respostas", "camada"),
    [
        ({"campo": "sinais"}, "to"),
        ({"campo": "nao", "dentro": "nao", "uso": "d"}, "dados"),
        ({"campo": "nao", "dentro": "nao", "uso": "a", "quem": "ti"}, "integ"),
        ({"campo": "nao", "dentro": "nao", "uso": "a", "quem": "fornecedor"}, "integ"),
        ({"campo": "nao", "dentro": "nao", "uso": "b"}, "integ"),
        ({"campo": "nao", "dentro": "nao", "uso": "g"}, "infra"),
        ({"campo": "nao", "dentro": "nao", "uso": "c"}, "seg"),
        ({"campo": "nao", "dentro": "nao", "uso": "f", "quem": "ti"}, "front"),
        ({"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}, "app"),
    ],
)
def test_a_tabela_das_regras(respostas, camada):
    r = RespostasDoRegistro(**respostas)
    assert camada_de(classificar(r), r.uso) == camada


@pytest.mark.parametrize(
    ("quem_dentro", "pai_desenvolvido"),
    [("mesmo", False), ("outro", False), ("aegea", False), ("aegea", True)],
)
def test_o_que_roda_dentro_herda_a_camada_do_pai(quem_dentro, pai_desenvolvido):
    r = RespostasDoRegistro(campo="nao", dentro="sim", pai="p", quem_dentro=quem_dentro)
    c = classificar(r, pai_e_desenvolvida=pai_desenvolvido)
    assert camada_de(c, r.uso, camada_do_pai="seg") == "seg"


def test_sem_natureza_nao_ha_camada():
    r = RespostasDoRegistro(campo="ns")
    assert camada_de(classificar(r), r.uso) is None
