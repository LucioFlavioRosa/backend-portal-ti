"""O cliente da Graph que lê o grupo do portal, com a Microsoft simulada."""

import httpx
import pytest

from app.seguranca import diretorio_entra, identidade_azure
from app.seguranca.diretorio_entra import DiretorioEntra, DiretorioIndisponivel


class _Resposta:
    def __init__(self, status: int, corpo: dict) -> None:
        self.status_code = status
        self._corpo = corpo

    def json(self) -> dict:
        return self._corpo


@pytest.fixture
def microsoft(monkeypatch):
    """Registra o que o cliente pede e responde como a Graph."""
    pedidos: dict[str, list] = {"token": [], "graph": []}
    paginas = {
        "primeira": {
            "value": [
                {"id": "o2", "displayName": "Bruna", "mail": "bruna@exemplo.invalid"},
                {
                    "id": "o1",
                    "displayName": "Ana",
                    "mail": None,
                    "userPrincipalName": "ana@exemplo.invalid",
                },
                {"id": "o3", "displayName": "Sem e-mail", "mail": None, "userPrincipalName": None},
            ],
            "@odata.nextLink": "https://graph.exemplo/segunda",
        },
        "segunda": {"value": [{"id": "o4", "displayName": "Caio", "mail": "caio@exemplo.invalid"}]},
    }

    def post(url, data, timeout):
        pedidos["token"].append(data)
        return _Resposta(200, {"access_token": "token-da-graph", "expires_in": 3600})

    def get(url, headers, timeout):
        pedidos["graph"].append((url, headers["Authorization"]))
        return _Resposta(200, paginas["segunda" if url.endswith("segunda") else "primeira"])

    monkeypatch.setattr(identidade_azure, "token_para_troca", lambda: "asercao-do-conteiner")
    monkeypatch.setattr(diretorio_entra.httpx, "post", post)
    monkeypatch.setattr(diretorio_entra.httpx, "get", get)
    return pedidos


def _diretorio() -> DiretorioEntra:
    return DiretorioEntra(tenant_id="tenant", client_id="cliente", grupo_id="grupo")


def test_le_todas_as_paginas_ordena_por_nome_e_ignora_quem_nao_tem_email(microsoft):
    membros = _diretorio().membros()
    assert [(m.oid, m.nome, m.email) for m in membros] == [
        ("o1", "Ana", "ana@exemplo.invalid"),
        ("o2", "Bruna", "bruna@exemplo.invalid"),
        ("o4", "Caio", "caio@exemplo.invalid"),
    ]
    primeira_url = microsoft["graph"][0][0]
    assert "/groups/grupo/transitiveMembers/microsoft.graph.user" in primeira_url
    assert microsoft["graph"][0][1] == "Bearer token-da-graph"


def test_pede_o_token_com_a_identidade_do_conteiner_e_sem_segredo(microsoft):
    _diretorio().membros()
    [pedido] = microsoft["token"]
    assert pedido["grant_type"] == "client_credentials"
    assert pedido["client_assertion"] == "asercao-do-conteiner"
    assert pedido["scope"] == "https://graph.microsoft.com/.default"
    assert "client_secret" not in pedido


def test_a_lista_e_o_token_sao_reaproveitados(microsoft):
    d = _diretorio()
    d.membros()
    d.membros()
    assert len(microsoft["token"]) == 1
    assert len(microsoft["graph"]) == 2  # as duas páginas, uma vez só


def test_recusa_da_graph_vira_diretorio_indisponivel(monkeypatch, microsoft):
    monkeypatch.setattr(
        diretorio_entra.httpx, "get", lambda url, headers, timeout: _Resposta(403, {})
    )
    with pytest.raises(DiretorioIndisponivel, match="403"):
        _diretorio().membros()


def test_falha_de_rede_vira_diretorio_indisponivel(monkeypatch, microsoft):
    def sem_rede(url, headers, timeout):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(diretorio_entra.httpx, "get", sem_rede)
    with pytest.raises(DiretorioIndisponivel):
        _diretorio().membros()
