"""A3 e A4: o funil nunca descarta a natureza final e nunca cresce."""

from dataclasses import replace

from app.dominio.classificacao import RespostasDoRegistro, classificar
from app.dominio.funil import NATUREZAS, avaliar, possiveis
from tests.test_a_natureza_sai_das_respostas import combinacoes

ORDEM_DA_TELA = ("quem", "dentro", "quem_dentro", "campo", "uso")


def _passos(final: RespostasDoRegistro):
    atual = RespostasDoRegistro()
    for campo in ORDEM_DA_TELA:
        valor = getattr(final, campo)
        if valor is None:
            continue
        atual = replace(atual, **{campo: valor})
        if campo == "quem_dentro":
            atual = replace(atual, pai=final.pai)
        yield atual


def test_sem_nenhuma_resposta_as_8_naturezas_sao_possiveis():
    assert possiveis(RespostasDoRegistro()) == frozenset(NATUREZAS)
    assert len(NATUREZAS) == 8


def test_nunca_descarta_a_final_e_nunca_cresce():
    casos = 0
    for respostas, pai_desenvolvido in combinacoes():
        final = classificar(respostas, pai_e_desenvolvida=pai_desenvolvido).natureza
        if not final:
            continue
        casos += 1
        anterior = None
        for passo in _passos(respostas):
            agora = possiveis(
                passo, pai_e_desenvolvida=pai_desenvolvido if passo.pai else None
            )
            assert final in agora, passo
            assert anterior is None or agora <= anterior, passo
            anterior = agora
    assert casos


def test_nao_sei_nao_estreita():
    respondida = possiveis(RespostasDoRegistro(uso="ns", quem="ns", campo="ns", dentro="ns"))
    assert respondida == possiveis(RespostasDoRegistro())


def test_pai_ainda_nao_escolhido_considera_desenvolvida_e_mercado():
    r = RespostasDoRegistro(campo="nao", dentro="sim", quem_dentro="aegea")
    assert possiveis(r) == {"desenvolvida", "extensao"}


def test_pai_conhecido_decide():
    r = RespostasDoRegistro(campo="nao", dentro="sim", pai="p", quem_dentro="aegea")
    assert possiveis(r, pai_e_desenvolvida=True) == {"desenvolvida"}
    assert possiveis(r, pai_e_desenvolvida=False) == {"extensao"}


def test_avaliar_diz_o_total_e_o_que_a_ultima_resposta_descartou():
    antes = RespostasDoRegistro(campo="nao")
    depois = replace(antes, dentro="nao")

    resultado = avaliar(depois, antes=antes, ultima="dentro")

    assert resultado.total == 8
    assert "modulo" not in resultado.possiveis
    d = resultado.descartadas_pela_ultima
    assert (d.pergunta, d.valor) == ("dentro", "nao")
    assert {"modulo", "extensao"} <= set(d.naturezas)
    assert resultado.falta and resultado.natureza is None


def test_avaliar_com_a_classificacao_completa_devolve_natureza_e_porque():
    r = RespostasDoRegistro(campo="sinais")
    resultado = avaliar(r)
    assert resultado.possiveis == ("automacao_to",)
    assert resultado.natureza == "automacao_to"
    assert resultado.porque
    assert resultado.descartadas_pela_ultima is None


def test_avaliar_mostra_o_que_falta_confirmar():
    resultado = avaliar(RespostasDoRegistro(campo="ns"))
    assert resultado.confirmar
    assert resultado.natureza is None


def test_a_ordem_das_possiveis_e_a_do_funil():
    resultado = avaliar(RespostasDoRegistro())
    assert resultado.possiveis == NATUREZAS


def test_sem_natureza_nao_pede_produto():
    assert avaliar(RespostasDoRegistro()).pede_produto_digital is False


def test_so_a_desenvolvida_pede_produto():
    r = RespostasDoRegistro(campo="nao", dentro="nao", uso="e", quem="fornecedor")
    assert avaliar(r).natureza == "produto_mercado"
    assert avaliar(r).pede_produto_digital is False
    r = RespostasDoRegistro(campo="nao", dentro="nao", uso="e", quem="ti")
    assert avaliar(r).pede_produto_digital is True


def test_natureza_que_nao_e_produto_nao_pede():
    r = RespostasDoRegistro(campo="sinais")
    assert avaliar(r).natureza == "automacao_to"
    assert avaliar(r).pede_produto_digital is False
