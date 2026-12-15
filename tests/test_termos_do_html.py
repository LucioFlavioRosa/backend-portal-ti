"""Os termos do back iguais aos do HTML e do CONTEXT (FN-2, §5 do plano FN, CA-334).

A completude, a quebra do selo, o bloqueio e as mensagens dizem o mesmo rótulo que a tela.
O canal ("Como pedir acesso ou suporte") e o link ("Link para pedir acesso ou suporte")
deixam de usar o mesmo rótulo; "A confirmar" sai do portal (D19, Q2).
"""

import re

import pytest

from app.casos_de_uso.editar_paisagem import MOTIVO_DA_QUEBRA
from app.casos_de_uso.ler_telas import _texto_da_base
from app.dominio.catalogo import regra_de_tecnologia
from app.dominio.classificacao import RespostasDoRegistro, classificar
from app.dominio.completude import CAMPOS_DA_CAMADA_1
from app.dominio.inventario import Recorte
from app.dominio.selo import bloqueio
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


@pytest.mark.parametrize(
    ("campo", "rotulo"),
    [
        ("o_que_faz", "Descrição"),
        ("situacao", "Status"),
        ("tolerancia", "Tolerância à parada"),
        ("acesso_canal", "Como pedir acesso ou suporte"),
        ("acesso_suporte", "Link para pedir acesso ou suporte"),
        ("n2", "N2 da torre e Responsável do N2"),
    ],
)
def test_ca334_a_completude_usa_o_rotulo_da_tela(campo, rotulo):
    assert CAMPOS_DA_CAMADA_1[campo][0] == rotulo


@pytest.mark.parametrize(
    ("coluna", "motivo"),
    [
        ("descricao", "Descrição alterada"),
        ("situacao", "Status alterado"),
        ("acesso_canal", "Como pedir acesso ou suporte alterado"),
        ("acesso_suporte_url", "Link para pedir acesso ou suporte alterado"),
    ],
)
def test_ca334_a_quebra_do_selo_usa_o_rotulo_da_tela(coluna, motivo):
    assert MOTIVO_DA_QUEBRA[coluna] == motivo


@pytest.mark.parametrize(
    ("n", "texto"), [(1, "Bloqueado: 1 pendência"), (3, "Bloqueado: 3 pendências")]
)
def test_ca334_o_bloqueio_do_selo_conta_pendencias(n, texto):
    comum = {"situacao": "em-uso", "na_fila": False, "divergencias_abertas": 0}
    assert bloqueio(**comum, pendentes=n) == texto


def test_ca334_a_situacao_fora_da_lista_pede_um_status(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "situacao": "inventada"},
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha um status da lista."


def test_ca334_o_inicio_diz_sem_resposta():
    texto = _texto_da_base(0, [], Recorte())
    assert texto == "Base: 0 sistemas ativos · fora: 0 sem resposta, 0 descontinuados"


def test_ca334_a_conexao_com_campo_em_nao_sei_nao_diz_a_confirmar():
    c = classificar(RespostasDoRegistro(campo="ns"))
    assert c.confirmar == "se conversa com equipamentos de campo"


def test_ca334_a_hospedagem_sem_resposta_nao_diz_a_confirmar():
    assert regra_de_tecnologia("sistema", ("confirmar",)).motivo.startswith(
        "Onde roda sem resposta"
    )


def test_ca334_o_registro_na_fila_diz_na_fila_de_classificacao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(
        cliente,
        csrf,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ns"},
    )
    eventos = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    textos = " ".join(e["texto"] for e in eventos)
    assert "na fila de classificação" in textos
    assert not re.search(r"(?i)a confirmar", textos)
