"""B1, B4 e C5b: a profundidade conta os "sim" da triagem."""

from itertools import product

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.profundidade import contar_sim, profundidade_da_triagem


def test_as_81_combinacoes_dao_a_profundidade_da_tabela():
    combinacoes = list(product(("sim", "nao", "nao_sei"), repeat=4))
    assert len(combinacoes) == 81
    for respostas in combinacoes:
        sim = respostas.count("sim")
        esperado = "basica" if sim <= 1 else "intermediaria" if sim == 2 else "profunda"
        # Processo crítico (pergunta 1) é no mínimo Intermediária (refinamento de campos, §6.2).
        if esperado == "basica" and respostas[0] == "sim":
            esperado = "intermediaria"
        assert profundidade_da_triagem(respostas) == esperado, respostas


def test_decisao_p1_nao_sei_conta_como_nao():
    """P1 de `PENDENCIAS.md`: se a decisão mudar, muda `contar_sim` e este teste."""
    assert contar_sim(("nao_sei", "sim", "nao_sei", "nao_sei")) == 1
    assert profundidade_da_triagem(("nao_sei", "sim", "nao_sei", "nao_sei")) == "basica"


def test_quatro_nao_sei_dao_basica():
    assert profundidade_da_triagem(("nao_sei",) * 4) == "basica"


@pytest.mark.parametrize(
    "respostas",
    [("sim",), ("sim",) * 5, ("sim", "nao", "talvez", "nao"), ()],
)
def test_triagem_precisa_de_quatro_respostas_validas(respostas):
    with pytest.raises(RegraViolada):
        profundidade_da_triagem(respostas)
