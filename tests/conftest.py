"""Antes de qualquer import: os testes mudam o banco por fora e precisam reler a cada pedido."""

import os

os.environ["LEITURAS_CACHE_SEGUNDOS"] = "0"


import pytest  # noqa: E402


@pytest.fixture
def catalogo_antes_da_0042(sessao):
    """Testa um mecanismo (resposta, evidência, restrição, derivado, varredura) com as perguntas
    que ele usava antes da 0042, que deixou na ficha só o que o modal de registro pergunta."""
    from tests.apoio_de_perguntas import restaurar_catalogo_antes_da_0042

    restaurar_catalogo_antes_da_0042(sessao)
