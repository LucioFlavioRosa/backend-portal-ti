"""Onde roda respondido no registro: nasce confirmado e já entra na matriz do Tech for Tech."""

# ruff: noqa: F401, F811

from app.dominio.dados_do_registro import FALTA_ONDE_RODA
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


def test_sem_resposta_o_registro_pede_onde_roda_e_a_carga_segue_a_proposta(
    cliente, csrf, area
):
    """O registro pela rota exige onde roda (CA-258); sem ele, como na carga, vale a proposta."""
    assert _recusado(cliente, csrf, area, []) == FALTA_ONDE_RODA
    corpo = {"respostas_do_registro": MERCADO, "modelo_gestao": "fornecedor"}
    a = apoio.registrar_como_carga(triagem=TRIAGEM, **corpo)
    assert a["paisagem"]["hospedagens"] == ["saas"]
    assert a["paisagem"]["hospedagem_confirmada"] is False
    # O que veio do registro não fica como proposta na Camada 1 (refinamento de campos, §6.1).
    assert _onde_roda(a) == "ok"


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


def _principal(cliente, csrf, area, quem: str) -> dict:
    respostas = {**MERCADO, "quem": quem}
    return _ativo(cliente, csrf, area, respostas_do_registro=respostas, hospedagens=["azure"])


def _dentro(principal: dict, quem_dentro: str) -> dict:
    return {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": quem_dentro}


def test_parte_de_solucao_da_aegea_herda_onde_roda_do_principal(cliente, csrf, area):
    """Desenvolvida dentro de outra desenvolvida vira `parte_de`, não módulo: também herda."""
    principal = _principal(cliente, csrf, area, "ti")
    parte = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(principal, "aegea"))
    assert parte["classificacao"]["parte_de_id"] == principal["id"]
    assert parte["paisagem"]["hospedagens"] == ["azure"]
    assert parte["paisagem"]["hospedagem_confirmada"] is False


def test_quem_fabricou_a_parte_sem_saber_tambem_herda(cliente, csrf, area):
    principal = _principal(cliente, csrf, area, "fornecedor")
    parte = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(principal, "ns"))
    assert parte["paisagem"]["hospedagens"] == ["azure"]


def test_quem_roda_dentro_de_outro_nao_escolhe_onde_roda(cliente, csrf, area):
    """A tela não pergunta; o servidor também não aceita, venha de onde vier."""
    principal = _principal(cliente, csrf, area, "fornecedor")
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            area.id,
            respostas_do_registro=_dentro(principal, "mesmo"),
            triagem=TRIAGEM,
            hospedagens=["onprem"],
        ),
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    assert "sistema principal" in r.json()["detalhe"]
