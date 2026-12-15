"""A tabela de rótulos lê uma linha por código e recusa linha torta ou código repetido."""

import pytest

from app.dominio.tabela_de_rotulos import rotulos_por_codigo


def test_le_uma_linha_por_codigo_na_ordem():
    tabela = rotulos_por_codigo("\n a | o A \n b | o B | com barra\n")
    assert list(tabela.items()) == [("a", "o A"), ("b", "o B | com barra")]


@pytest.mark.parametrize("texto", ["a", "a |", "| texto", "a | x\na | y"])
def test_recusa_linha_sem_parte_ou_codigo_repetido(texto):
    with pytest.raises(ValueError):
        rotulos_por_codigo(texto)
