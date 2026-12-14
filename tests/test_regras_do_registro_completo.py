"""Registro em fluxo único: as regras puras do corpo do registro completo, sem banco (CA-211)."""

from uuid import UUID

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.registro_completo import Pontas, conferir_corpo, pontas_da_ligacao

NOVO = UUID("00000000-0000-0000-0000-00000000000a")
OUTRO = UUID("00000000-0000-0000-0000-00000000000b")


def test_ca211_a_mesma_pergunta_respondida_duas_vezes_e_recusada():
    with pytest.raises(RegraViolada, match="mesma pergunta"):
        conferir_corpo(perguntas=["o2", "i10", "o2"], total_de_ligacoes=0, sem_dados=False)


def test_ru_p8_a_plataforma_nao_vem_como_resposta_da_ficha():
    # RU-P8: a plataforma em que ele roda vem em `ferramenta_id`, não como a resposta `a3`.
    with pytest.raises(RegraViolada, match="ferramenta_id|plataforma"):
        conferir_corpo(perguntas=["o2", "a3"], total_de_ligacoes=0, sem_dados=False)


def test_ru_p2_ate_50_ligacoes_passam_e_a_51a_e_recusada():
    # RU-P2: o teto provisório do registro é 50 ligações.
    conferir_corpo(perguntas=[], total_de_ligacoes=50, sem_dados=False)
    with pytest.raises(RegraViolada, match="50"):
        conferir_corpo(perguntas=[], total_de_ligacoes=51, sem_dados=False)


def test_ca211_nao_troca_dados_com_integracoes_informadas_e_recusado():
    conferir_corpo(perguntas=[], total_de_ligacoes=0, sem_dados=True)
    with pytest.raises(
        RegraViolada, match="^Marque que não troca dados só quando não houver integração.$"
    ):
        conferir_corpo(perguntas=[], total_de_ligacoes=1, sem_dados=True)


@pytest.mark.parametrize(
    ("sentido", "esperado"),
    [
        ("recebe", Pontas(origem_id=OUTRO, destino_id=NOVO)),
        ("envia", Pontas(origem_id=NOVO, destino_id=OUTRO)),
    ],
)
def test_ca211_ligacao_com_ativo_do_inventario_sai_do_sentido(sentido, esperado):
    assert pontas_da_ligacao(NOVO, sentido=sentido, destino_id=OUTRO) == esperado


def test_ca211_sistema_externo_tem_o_ativo_novo_como_origem_e_guarda_o_sentido():
    assert pontas_da_ligacao(NOVO, sentido="envia", destino_externo="ERP da matriz") == Pontas(
        origem_id=NOVO, destino_externo="ERP da matriz", sentido_externo="envia"
    )


def test_ca211_sistema_externo_sem_sentido_segue_para_a_conferencia_da_ligacao():
    # A frase da recusa é a de `conferir_ligacao`, a mesma de `PUT /dependencias` (CA-204).
    assert pontas_da_ligacao(NOVO, sentido=None, destino_externo="ERP").sentido_externo is None


@pytest.mark.parametrize("sentido", [None, "depende", ""])
def test_ca211_ligacao_com_ativo_do_inventario_sem_sentido_valido_e_recusada(sentido):
    with pytest.raises(RegraViolada, match="recebe .* envia"):
        pontas_da_ligacao(NOVO, sentido=sentido, destino_id=OUTRO)


def test_ca211_ativo_e_sistema_externo_na_mesma_linha_chegam_os_dois_a_conferencia():
    # `conferir_ligacao` recusa os dois juntos; perder o externo aqui calaria a recusa.
    pontas = pontas_da_ligacao(NOVO, sentido="envia", destino_id=OUTRO, destino_externo="ERP")
    assert (pontas.destino_id, pontas.destino_externo) == (OUTRO, "ERP")
