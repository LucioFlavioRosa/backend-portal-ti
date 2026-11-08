"""Onde roda respondido no registro: nasce confirmado e já entra na matriz do Tech for Tech."""

# ruff: noqa: F401, F811

from tests import apoio_de_ativos as apoio
from tests.test_uma_base_so import (
    MERCADO,
    TRIAGEM,
    _ativo,
    _cache_limpo,
    area,
    cliente,
    csrf,
    sessao,
)


def _onde_roda(ficha: dict) -> str:
    return {c["chave"]: c for c in ficha["camada_1"]}["onde_roda"]["situacao"]


def test_onde_roda_escolhido_no_registro_nasce_confirmado(cliente, csrf, area):
    a = _ativo(cliente, csrf, area, hospedagens=["azure", "onprem"])
    assert sorted(a["paisagem"]["hospedagens"]) == ["azure", "onprem"]
    assert a["paisagem"]["hospedagem_confirmada"] is True
    assert _onde_roda(a) == "ok"


def test_produto_de_mercado_no_azure_da_aegea_nao_vira_saas(cliente, csrf, area):
    """A proposta SaaS do fornecedor é só palpite: a resposta da pessoa vale."""
    corpo = {"respostas_do_registro": MERCADO, "modelo_gestao": "fornecedor"}
    a = _ativo(cliente, csrf, area, hospedagens=["azure"], **corpo)
    assert a["paisagem"]["hospedagens"] == ["azure"]


def test_o_ativo_entra_na_celula_da_matriz(cliente, csrf, area):
    a = _ativo(cliente, csrf, area, hospedagens=["azure"])
    d = cliente.get("/api/tech-for-tech/onde-roda").json()
    celulas = {(c["camada"], c["host"]): c["ids"] for c in d["celulas"]}
    assert a["id"] in celulas[(a["camada_arquitetura"], "azure")]


def test_sem_resposta_segue_a_proposta_de_antes(cliente, csrf, area):
    """Não sei no assistente: nada vem, e vale a proposta do registro, sem confirmar."""
    corpo = {"respostas_do_registro": MERCADO, "modelo_gestao": "fornecedor"}
    a = _ativo(cliente, csrf, area, **corpo)
    assert a["paisagem"]["hospedagens"] == ["saas"]
    assert a["paisagem"]["hospedagem_confirmada"] is False
    assert _onde_roda(a) == "proposta"


def _recusado(cliente, csrf, area, hospedagens):
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            area.id, respostas_do_registro=MERCADO, triagem=TRIAGEM, hospedagens=hospedagens
        ),
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    return r.json()["detalhe"]


def test_hospedagem_fora_da_lista_recusa_o_registro(cliente, csrf, area):
    assert "opções da lista" in _recusado(cliente, csrf, area, ["aws"])


def test_a_confirmar_nao_e_resposta_no_registro(cliente, csrf, area):
    """Quem não sabe não manda nada; "a confirmar" junto de uma resposta seria contraditório."""
    assert "opções da lista" in _recusado(cliente, csrf, area, ["confirmar"])
    assert "opções da lista" in _recusado(cliente, csrf, area, ["azure", "confirmar"])
