"""A regra pura da busca por palavras, sem banco."""

from app.dominio.busca_por_palavras import MAXIMO_DE_PALAVRAS, palavras


def test_separa_em_palavras_sem_acento_e_minusculas():
    assert palavras("  Pessoa  Grupo 1 ") == ["pessoa", "grupo", "1"]
    assert palavras("CONCEIÇÃO") == ["conceicao"]


def test_vazio_nao_tem_palavra():
    assert palavras(None) == []
    assert palavras("   ") == []


def test_texto_colado_e_cortado():
    assert len(palavras(" ".join(["a"] * 20))) == MAXIMO_DE_PALAVRAS
