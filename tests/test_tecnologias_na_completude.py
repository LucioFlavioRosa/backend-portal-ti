"""`TECNOLOGIAS_NA_COMPLETUDE`: a ficha, a base do inventário e a prévia do registro."""

import pytest

from app.casos_de_uso import base_do_inventario, ler_ficha, registrar_ativo
from app.configuracao import Configuracao, obter_configuracao
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_registro_do_refinamento import DESENVOLVIDA


@pytest.fixture(params=[True, False], ids=["ligada", "desligada"])
def ligada(request, monkeypatch):
    configuracao = obter_configuracao().model_copy(
        update={"tecnologias_na_completude": request.param}
    )
    for modulo in (ler_ficha, base_do_inventario, registrar_ativo):
        monkeypatch.setattr(modulo, "obter_configuracao", lambda: configuracao)
    return request.param


def test_ca3_desligada_por_padrao_e_a_variavel_de_ambiente_liga(monkeypatch):
    """O modal não pergunta tecnologias: elas saem da completude por padrão (11/12/2026)."""
    monkeypatch.delenv("TECNOLOGIAS_NA_COMPLETUDE", raising=False)
    assert Configuracao().tecnologias_na_completude is False
    monkeypatch.setenv("TECNOLOGIAS_NA_COMPLETUDE", "true")
    assert Configuracao().tecnologias_na_completude is True


def test_a_ficha_sem_tecnologia_so_pede_o_campo_com_a_configuracao_ligada(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    ligada,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    situacao = {c["chave"]: c["situacao"] for c in f["camada_1"]}["tecnologias"]
    pendente = any(p["chave"] == "tecnologias" for p in f["pendencias"])
    assert situacao == ("falta" if ligada else "na")
    assert pendente is ligada
    na_base = next(a for a in base_do_inventario.carregar(sessao) if str(a.id) == f["id"])
    assert na_base.completude == pytest.approx(f["completude"])
    assert na_base.pendencias == len(f["pendencias"])


def test_a_previa_do_registro_conta_um_campo_a_menos_sem_tecnologias(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    ligada,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = {
        "triagem": ["nao", "sim", "sim", "nao"],
        "respostas_do_registro": {**DESENVOLVIDA},
        "modelo_gestao": "ti",
        "hospedagens": ["azure"],
    }
    r = cliente.post("/api/registro/profundidade", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["campos_da_camada_1"] == (7 if ligada else 6)
