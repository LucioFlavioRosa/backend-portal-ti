"""As ligações com sistemas fora do inventário, agrupadas por nome (CA-420, CA-421), sem banco."""

from __future__ import annotations

from uuid import uuid4

from app.dominio.fora_do_inventario import Citacao, agrupar_citacoes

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
