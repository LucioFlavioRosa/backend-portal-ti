"""O aviso do registro e o motivo da fila listam todas as respostas "Não sei" (README de
refinamento de campos, B4), na ordem da tela e só as perguntas que a tela mostra."""

from app.dominio.classificacao import (
    RespostasDoRegistro,
    falta_saber,
    respostas_desconhecidas,
)
from app.dominio.funil import avaliar


def test_lista_todas_as_respostas_nao_sei_na_ordem_da_tela():
    r = RespostasDoRegistro(quem="ns", dentro="ns", campo="ns", uso="ns")
    assert respostas_desconhecidas(r) == (
        "quem construiu",
        "se roda dentro de outro sistema",
        "se conversa com equipamentos de campo",
        "o uso principal",
    )


def test_sem_nao_sei_a_lista_e_vazia():
    r = RespostasDoRegistro(quem="ti", dentro="nao", campo="nao", uso="e")
    assert respostas_desconhecidas(r) == ()


def test_quem_fez_a_parte_so_conta_quando_roda_dentro_de_outro_sistema():
    dentro = RespostasDoRegistro(quem="ti", dentro="sim", pai="x", quem_dentro="ns", campo="nao")
    fora = RespostasDoRegistro(quem="ti", dentro="nao", quem_dentro="ns", campo="nao", uso="e")
    assert respostas_desconhecidas(dentro) == ("quem fez esta parte",)
    assert respostas_desconhecidas(fora) == ()


def test_quem_fez_a_parte_conta_mesmo_com_equipamento_de_campo():
    """A tela mostra "Quem fabricou esta parte?" sempre que roda dentro de outro sistema."""
    r = RespostasDoRegistro(quem="ti", dentro="sim", pai="x", quem_dentro="ns", campo="sinais")
    assert respostas_desconhecidas(r) == ("quem fez esta parte",)


def test_o_uso_nao_conta_quando_a_tela_nao_pergunta():
    """Rodando dentro de outro sistema, ou conversando com o campo, a tela não pergunta o uso."""
    dentro = RespostasDoRegistro(quem="ti", dentro="sim", pai="x", quem_dentro="mesmo", uso="ns")
    campo = RespostasDoRegistro(quem="ti", dentro="nao", campo="sinais", uso="ns")
    assert respostas_desconhecidas(dentro) == ()
    assert respostas_desconhecidas(campo) == ()


def test_o_texto_junta_tudo_sem_repetir_a_confirmar():
    r = RespostasDoRegistro(quem="ns", dentro="nao", campo="ns", uso="e")
    texto = falta_saber(r)
    assert texto == "Falta saber: quem construiu, se conversa com equipamentos de campo."
    assert "a confirmar" not in texto


def test_sem_nao_sei_nao_ha_texto():
    assert falta_saber(RespostasDoRegistro(quem="ti", dentro="nao", campo="nao", uso="e")) is None


def test_o_funil_devolve_a_lista_inteira():
    r = RespostasDoRegistro(quem="ns", dentro="ns", campo="ns")
    assert avaliar(r).desconhecidas == (
        "quem construiu",
        "se roda dentro de outro sistema",
        "se conversa com equipamentos de campo",
    )
