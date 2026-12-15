"""O aviso de vários nomes num campo de pessoa (FN-2, C.3, D21, CA-335). Regra pura, sem banco."""

import pytest

from app.dominio.nome_de_pessoa import parece_varias_pessoas


@pytest.mark.parametrize(
    "nome",
    [
        "Ana Souza, Bia Lima",
        "Ana; Bia",
        "Ana/Bia",
        "Ana Souza e Bia Lima",
        "Ana E Bia",
        "Ana, Bia, Caio, Duda e Edu",
        # A5: o falso positivo é aceito, porque o aviso não bloqueia.
        "Silva e Souza Ltda",
    ],
)
def test_ca335_separador_entre_nomes_parece_varias_pessoas(nome):
    assert parece_varias_pessoas(nome)


@pytest.mark.parametrize(
    "nome",
    [
        "Ana Souza",
        "Maria Eduarda da Silva",
        "José Emílio",
        "Ana Souza,",
        " / ",
        "",
        None,
    ],
)
def test_ca335_nome_simples_nao_parece_varias_pessoas(nome):
    assert not parece_varias_pessoas(nome)
