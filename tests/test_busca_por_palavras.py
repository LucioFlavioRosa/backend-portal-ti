"""A regra pura da busca por palavras, sem banco."""

import unicodedata

from app.dominio.busca_por_palavras import COM_ACENTO, SEM_ACENTO, palavras, sem_acento


def test_separa_em_palavras_sem_acento_e_minusculas():
    assert palavras("  Pessoa  Grupo 1 ") == ["pessoa", "grupo", "1"]
    assert palavras("CONCEIÇÃO") == ["conceicao"]


def test_vazio_nao_tem_palavra():
    assert palavras(None) == []
    assert palavras("   ") == []


def test_todas_as_palavras_contam():
    """A rota já limita o texto a 100 caracteres: cortar palavras ignoraria parte da busca."""
    assert len(palavras(" ".join(f"p{n}" for n in range(20)))) == 20


def test_texto_decomposto_vira_o_mesmo_que_o_composto():
    assert sem_acento(unicodedata.normalize("NFD", "Conceição")) == "conceicao"


def test_o_mapa_do_banco_e_o_mesmo_do_python():
    """O `translate` do banco usa estas duas cadeias: elas precisam casar letra a letra."""
    assert len(COM_ACENTO) == len(SEM_ACENTO)
    assert sem_acento(COM_ACENTO) == SEM_ACENTO.lower()


def test_i_com_ponto_vira_i_nas_duas_pontas():
    """No Python, "İ".lower() é "i" + ponto combinante; no banco, `lower` dá "i"."""
    assert sem_acento("İpek") == "ipek"
