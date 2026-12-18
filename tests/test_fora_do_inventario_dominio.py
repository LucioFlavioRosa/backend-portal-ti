"""As ligações com sistemas fora do inventário, agrupadas por nome (CA-420, CA-421), sem banco."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.fora_do_inventario import (
    Citacao,
    agrupar_citacoes,
    conferir_juncao,
    o_igual_primeiro,
)

A, B, C = uuid4(), uuid4(), uuid4()


def test_agrupa_pelo_nome_normalizado_e_conta_ativos_distintos():
    """CA-420: grafias que só mudam acento, caixa e espaço são o mesmo sistema."""
    citacoes = [
        Citacao(A, "Folha Antiga", "recebe"),
        Citacao(A, "folha  antiga", "envia"),
        Citacao(B, "Fólha Antiga", "recebe"),
    ]
    (sistema,) = agrupar_citacoes(citacoes, registrados=set())
    assert sistema.chave == "folha antiga"
    assert sistema.n_ativos == 2
    assert sistema.sentidos_por_ativo == {A: ("envia", "recebe"), B: ("recebe",)}


def test_o_nome_exibido_e_a_grafia_mais_citada_e_no_empate_a_primeira_em_ordem_alfabetica():
    mais_citada = [
        Citacao(A, "folha antiga", "recebe"),
        Citacao(B, "folha antiga", "recebe"),
        Citacao(C, "Folha Antiga", "envia"),
    ]
    # A mais citada vence mesmo perdendo no desempate alfabético.
    assert agrupar_citacoes(mais_citada, registrados=set())[0].nome == "folha antiga"
    empate = [Citacao(A, "folha antiga", "recebe"), Citacao(B, "Folha Antiga", "recebe")]
    assert agrupar_citacoes(empate, registrados=set())[0].nome == "Folha Antiga"


def test_o_mesmo_ativo_citando_a_mesma_grafia_varias_vezes_conta_uma_vez_na_grafia():
    citacoes = [
        Citacao(A, "folha antiga", "recebe"),
        Citacao(A, "folha antiga", "envia"),
        Citacao(B, "Folha Antiga", "recebe"),
    ]
    # Uma citação por ativo e grafia: empate, e a ordem alfabética escolhe.
    assert agrupar_citacoes(citacoes, registrados=set())[0].nome == "Folha Antiga"


def test_mais_citados_primeiro_e_o_nome_no_empate():
    citacoes = [
        Citacao(A, "Zeta", "recebe"),
        Citacao(B, "Zeta", "recebe"),
        Citacao(A, "beta", "recebe"),
        Citacao(A, "Alfa", "envia"),
    ]
    # O mais citado vem primeiro mesmo sendo o último na ordem alfabética.
    assert [s.nome for s in agrupar_citacoes(citacoes, registrados=set())] == [
        "Zeta",
        "Alfa",
        "beta",
    ]


def test_o_nome_que_bate_com_ativo_registrado_sai_da_lista():
    """CA-421: a mesma regra do nome duplicado do registro."""
    citacoes = [Citacao(A, "Folha Antiga", "recebe"), Citacao(B, "Outro Sistema", "envia")]
    sistemas = agrupar_citacoes(citacoes, registrados={"folha antiga"})
    assert [s.nome for s in sistemas] == ["Outro Sistema"]


def test_sentido_nao_informado_nao_entra_na_lista_de_sentidos():
    (sistema,) = agrupar_citacoes([Citacao(A, "Folha Antiga", None)], registrados=set())
    assert sistema.n_ativos == 1
    assert sistema.sentidos_por_ativo == {A: ()}


# -- juntar nomes (CA-424, CA-426) --------------------------------------------------


def test_ca424_o_nome_juntado_entra_na_linha_do_principal_somando_ativos_distintos():
    citacoes = [
        Citacao(A, "Folha Antiga", "recebe"),
        Citacao(B, "Folha Velha", "envia"),
        Citacao(C, "folha velha", "envia"),
        Citacao(A, "Folha Velha", "envia"),
    ]
    (sistema,) = agrupar_citacoes(
        citacoes, registrados=set(), principal_de={"folha velha": "folha antiga"}
    )
    assert (sistema.chave, sistema.nome) == ("folha antiga", "Folha Antiga")
    assert sistema.n_ativos == 3
    assert sistema.sentidos_por_ativo[A] == ("envia", "recebe")
    assert sistema.juntados == {"folha velha": "Folha Velha"}


def test_ca424_sem_citacao_do_principal_o_nome_exibido_vem_do_grupo():
    (sistema,) = agrupar_citacoes(
        [Citacao(A, "Folha Velha", "envia")],
        registrados=set(),
        principal_de={"folha velha": "folha antiga"},
    )
    assert (sistema.chave, sistema.nome) == ("folha antiga", "Folha Velha")


def test_ca426_principal_registrado_tira_o_grupo_todo_da_lista():
    citacoes = [Citacao(A, "Folha Antiga", "recebe"), Citacao(B, "Folha Velha", "envia")]
    assert (
        agrupar_citacoes(
            citacoes,
            registrados={"folha antiga"},
            principal_de={"folha velha": "folha antiga"},
        )
        == []
    )


def test_ca426_nome_juntado_registrado_deixa_de_contar_mas_segue_para_separar():
    citacoes = [Citacao(A, "Folha Antiga", "recebe"), Citacao(B, "Folha Velha", "envia")]
    (sistema,) = agrupar_citacoes(
        citacoes, registrados={"folha velha"}, principal_de={"folha velha": "folha antiga"}
    )
    assert (sistema.nome, sistema.n_ativos) == ("Folha Antiga", 1)
    assert sistema.juntados == {"folha velha": "Folha Velha"}


CITADOS = {"folha antiga", "folha velha", "folha nova", "folha"}


def test_ca426_conferir_juncao_recusa_grupo_vigente_cadeia_e_o_proprio_nome():
    vigentes = {"folha velha": "folha antiga"}
    conferir_juncao("folha nova", "folha antiga", vigentes, citados=CITADOS)
    for nome, principal in (("folha velha", "folha nova"), ("folha antiga", "folha nova")):
        with pytest.raises(Conflito):
            conferir_juncao(nome, principal, vigentes, citados=CITADOS)
    with pytest.raises(Conflito):
        conferir_juncao("folha nova", "folha velha", vigentes, citados=CITADOS)
    for nome, principal in (("folha", "folha"), ("", "folha")):
        with pytest.raises(RegraViolada):
            conferir_juncao(nome, principal, vigentes, citados=CITADOS)


def test_conferir_juncao_recusa_nome_que_nenhuma_ligacao_cita():
    for nome, principal in (("folha nova", "inexistente"), ("inexistente", "folha nova")):
        with pytest.raises(RegraViolada):
            conferir_juncao(nome, principal, {}, citados=CITADOS)

def test_ca425_juncao_cujo_nome_ninguem_cita_mais_segue_visivel_para_separar():
    (sistema,) = agrupar_citacoes(
        [Citacao(A, "Folha Antiga", "recebe")],
        registrados=set(),
        principal_de={"folha velha": "folha antiga"},
    )
    assert sistema.juntados == {"folha velha": "folha velha"}

def test_conferir_juncao_recusa_nome_normalizado_acima_do_tamanho_da_tabela():
    longo = "a" * 1001
    with pytest.raises(RegraViolada):
        conferir_juncao(longo, "folha antiga", {}, citados={longo, "folha antiga"})


def test_ca427_o_igual_vem_primeiro_e_o_resto_segue_na_ordem():
    sistemas = agrupar_citacoes(
        [
            Citacao(A, "Portal 1", "recebe"),
            Citacao(B, "Portal 1", "envia"),
            Citacao(A, "Portal", None),
            Citacao(C, "Portal 2", "recebe"),
        ],
        registrados=set(),
    )
    assert [s.chave for s in sistemas] == ["portal 1", "portal", "portal 2"]
    assert [s.chave for s in o_igual_primeiro(sistemas, "portal 2")] == [
        "portal 2",
        "portal 1",
        "portal",
    ]
    assert o_igual_primeiro(sistemas, None) == sistemas
