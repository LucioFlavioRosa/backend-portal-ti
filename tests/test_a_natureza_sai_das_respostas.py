"""A1: as 2.400 combinações dão a natureza da regra. A tabela-verdade é escrita à parte."""

from itertools import product

import pytest

from app.dominio.classificacao import RespostasDoRegistro, classificar

QUEM = ("fornecedor", "ti", "fabrica", "area", "livre", "ns")
DENTRO = ("nao", "sim", "ns")
QUEM_DENTRO = ("mesmo", "outro", "aegea", "ns")
CAMPO = ("nao", "usa", "sinais", "supervisorio", "ns")
USO = ("e", "f", "d", "a", "b", "g", "c", "ns")

NOSSO = {"ti", "fabrica", "area"}


def verdade(r: RespostasDoRegistro, pai_desenvolvido: bool) -> str:
    """§2.2 das regras, transcrita como tabela. Interrogação é fila."""
    if r.campo == "ns":
        return "?"
    if r.campo in {"sinais", "supervisorio"}:
        return "automacao_to"
    if r.dentro == "ns":
        return "?"
    if r.dentro == "sim":
        return {
            "ns": "?",
            "mesmo": "modulo",
            "outro": "extensao",
            "aegea": "desenvolvida" if pai_desenvolvido else "extensao",
        }[r.quem_dentro]
    if r.uso == "ns":
        return "?"
    if r.uso == "d":
        return "dados"
    if r.uso in {"b", "c", "g"}:
        return "componente"
    if r.quem == "ns":
        return "?"
    if r.uso == "a":
        return "automacao" if r.quem in NOSSO else "produto_mercado"
    return "desenvolvida" if r.quem in NOSSO else "produto_mercado"


def combinacoes():
    for quem, dentro, campo, uso in product(QUEM, DENTRO, CAMPO, USO):
        if dentro == "sim":
            for quem_dentro, pai_desenvolvido in product(QUEM_DENTRO, (True, False)):
                yield (
                    RespostasDoRegistro(
                        campo=campo, dentro=dentro, pai="pai", quem_dentro=quem_dentro,
                        uso=uso, quem=quem,
                    ),
                    pai_desenvolvido,
                )
        else:
            yield RespostasDoRegistro(campo=campo, dentro=dentro, uso=uso, quem=quem), False


def test_as_2400_combinacoes_dao_a_natureza_da_regra_e_786_vao_para_a_fila():
    casos = list(combinacoes())
    assert len(casos) == 2400

    na_fila = 0
    for respostas, pai_desenvolvido in casos:
        c = classificar(respostas, pai_e_desenvolvida=pai_desenvolvido)
        esperado = verdade(respostas, pai_desenvolvido)
        assert (c.natureza or "?") == esperado, respostas
        assert c.falta is None, respostas
        if esperado == "?":
            na_fila += 1
            assert c.vai_para_a_fila and c.confirmar, respostas
        else:
            assert not c.vai_para_a_fila and c.porque, respostas
    assert na_fila == 786


@pytest.mark.parametrize(
    ("respostas", "trecho"),
    [
        ({}, "equipamentos"),
        ({"campo": "nao"}, "dentro de outro sistema"),
        ({"campo": "nao", "dentro": "sim"}, "sistema principal"),
        ({"campo": "nao", "dentro": "sim", "pai": "p"}, "quem fez"),
        ({"campo": "nao", "dentro": "nao"}, "uso principal"),
        ({"campo": "nao", "dentro": "nao", "uso": "e"}, "quem construiu"),
    ],
)
def test_pergunta_faltando_devolve_falta_e_nao_vai_para_a_fila(respostas, trecho):
    c = classificar(RespostasDoRegistro(**respostas))
    assert c.natureza is None
    assert trecho in c.falta.lower()
    assert not c.vai_para_a_fila


def test_modulo_guarda_o_pai():
    c = classificar(
        RespostasDoRegistro(campo="nao", dentro="sim", pai="p", quem_dentro="mesmo")
    )
    assert (c.natureza, c.pai, c.subtipo, c.parte_de) == ("modulo", "p", None, None)


@pytest.mark.parametrize(
    ("quem_dentro", "pai_desenvolvido", "esperado"),
    [
        ("outro", False, ("extensao", "p", "terceiro", None)),
        ("aegea", False, ("extensao", "p", "aegea", None)),
        ("aegea", True, ("desenvolvida", None, None, "p")),
    ],
)
def test_extensao_e_parte_de_solucao_propria(quem_dentro, pai_desenvolvido, esperado):
    c = classificar(
        RespostasDoRegistro(campo="nao", dentro="sim", pai="p", quem_dentro=quem_dentro),
        pai_e_desenvolvida=pai_desenvolvido,
    )
    assert (c.natureza, c.pai, c.subtipo, c.parte_de) == esperado


def test_quem_dentro_nao_sei_guarda_o_pai_e_vai_para_a_fila():
    c = classificar(
        RespostasDoRegistro(campo="nao", dentro="sim", pai="p", quem_dentro="ns")
    )
    assert c.vai_para_a_fila
    assert c.pai == "p"


def test_equipamento_de_campo_vence_o_resto():
    c = classificar(RespostasDoRegistro(campo="sinais", dentro="sim", quem_dentro="mesmo"))
    assert c.natureza == "automacao_to"
    assert c.pai is None
