"""Antes de qualquer import: os testes mudam o banco por fora e precisam reler a cada pedido."""

import os

os.environ["LEITURAS_CACHE_SEGUNDOS"] = "0"


import pytest  # noqa: E402


def pytest_collection_modifyitems(config, items):
    """Pula o que confere papéis do banco quando a suíte roda nas migrations da Aegea.

    A identidade do back é dona da base lá: não há `painel_app` nem `painel_concessao`.
    """
    if os.environ.get("MIGRATIONS_DE_TESTE", "migrations") == "migrations":
        return
    pular = pytest.mark.skip(reason="papéis restritos do banco não existem nas migrations da Aegea")
    for item in items:
        if item.get_closest_marker("papeis_do_banco"):
            item.add_marker(pular)


@pytest.fixture
def catalogo_antes_da_0042(sessao):
    """Restaura o catálogo de antes da 0042 na transação do teste (perguntas antigas, mecanismo).

    Para testar resposta, evidência, restrição, derivado e varredura com as perguntas que eles
    usavam; a 0042 deixou na ficha só o que o modal de registro pergunta."""
    from tests.apoio_de_perguntas import restaurar_catalogo_antes_da_0042

    restaurar_catalogo_antes_da_0042(sessao)
