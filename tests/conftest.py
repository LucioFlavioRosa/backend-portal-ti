"""Antes de qualquer import: os testes mudam o banco por fora e precisam reler a cada pedido."""

import os

os.environ["LEITURAS_CACHE_SEGUNDOS"] = "0"


import pytest  # noqa: E402


@pytest.fixture
def catalogo_antes_da_0042(sessao):
    """Restaura o catálogo de antes da 0042 na transação do teste (perguntas antigas, mecanismo).

    Para testar resposta, evidência, restrição, derivado e varredura com as perguntas que eles
    usavam; a 0042 deixou na ficha só o que o modal de registro pergunta."""
    from tests.apoio_de_perguntas import restaurar_catalogo_antes_da_0042

    restaurar_catalogo_antes_da_0042(sessao)
