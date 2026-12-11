"""Registro em fluxo único: `POST /api/ativos` com os blocos da ficha, pela API e com banco."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo
from app.dominio.dependencias import SEM_DADOS_COM_INTEGRACAO
from app.dominio.registro_completo import (
    LIGACAO_SEM_SENTIDO,
    PERGUNTA_REPETIDA,
    PLATAFORMA_COMO_RESPOSTA,
)
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def _ativos(s) -> int:
    return s.scalar(select(func.count()).select_from(Ativo))


@pytest.mark.parametrize(
    ("ajustes", "frase"),
    [
        (
            {"respostas_da_ficha": [{"pergunta_id": "o2"}, {"pergunta_id": "o2"}]},
            PERGUNTA_REPETIDA,
        ),
        (
            {"respostas_da_ficha": [{"pergunta_id": "a3", "valor": "Power Automate"}]},
            PLATAFORMA_COMO_RESPOSTA,
        ),
        ({"ligacoes": [{"sentido": "depende", "destino_id": str(uuid4())}]}, LIGACAO_SEM_SENTIDO),
        (
            {"sem_dados": True, "ligacoes": [{"sentido": "envia", "destino_externo": "ERP"}]},
            SEM_DADOS_COM_INTEGRACAO,
        ),
    ],
    ids=["pergunta-repetida", "a3-ru-p8", "sentido-invalido", "sem-dados-com-ligacao"],
)
def test_ca211_o_corpo_e_conferido_antes_de_gravar(cliente, sessao, ajustes, frase):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = _ativos(sessao)

    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(**ajustes), headers=csrf)

    assert r.status_code == 422, r.text
    assert r.json()["detalhe"] == frase
    assert _ativos(sessao) == antes
