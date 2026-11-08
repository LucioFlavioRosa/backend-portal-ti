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
            "@odata.nextLink": f"{diretorio_entra.GRAPH}/groups/grupo/segunda",
        },
        "segunda": {"value": [{"id": "o4", "displayName": "Caio", "mail": "caio@exemplo.invalid"}]},
    }

    def post(url, data, timeout):
        pedidos["token"].append(data)
        return _Resposta(200, {"access_token": "token-da-graph", "expires_in": 3600})

    def get(url, headers, timeout):
        pedidos["graph"].append((url, headers["Authorization"]))
        return _Resposta(200, paginas["segunda" if url.endswith("/segunda") else "primeira"])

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


class _JsonQuebrado(_Resposta):
    def json(self) -> dict:
        raise ValueError("não é JSON")


@pytest.mark.parametrize(
    "resposta",
    [
        _JsonQuebrado(200, {}),
        _Resposta(200, {"value": "não é lista"}),
        _Resposta(200, {"value": [{"id": 1, "mail": ["não é texto"]}]}),
    ],
)
def test_resposta_malformada_da_graph_vira_diretorio_indisponivel(monkeypatch, microsoft, resposta):
    monkeypatch.setattr(diretorio_entra.httpx, "get", lambda url, headers, timeout: resposta)
    with pytest.raises(DiretorioIndisponivel):
        _diretorio().membros()


def test_token_sem_access_token_vira_diretorio_indisponivel(monkeypatch, microsoft):
    monkeypatch.setattr(
        diretorio_entra.httpx, "post", lambda url, data, timeout: _Resposta(200, {"erro": "x"})
    )
    with pytest.raises(DiretorioIndisponivel):
        _diretorio().membros()


def test_link_da_proxima_pagina_fora_da_graph_nao_recebe_o_token(monkeypatch, microsoft):
    def get(url, headers, timeout):
        microsoft["graph"].append((url, headers["Authorization"]))
        return _Resposta(200, {"value": [], "@odata.nextLink": "https://outro.exemplo/roubo"})

    monkeypatch.setattr(diretorio_entra.httpx, "get", get)
    with pytest.raises(DiretorioIndisponivel):
        _diretorio().membros()
    assert all("outro.exemplo" not in url for url, _ in microsoft["graph"])


def test_link_da_proxima_pagina_repetido_nao_vira_loop(monkeypatch, microsoft):
    def get(url, headers, timeout):
        microsoft["graph"].append((url, headers["Authorization"]))
        return _Resposta(
            200, {"value": [], "@odata.nextLink": f"{diretorio_entra.GRAPH}/groups/grupo/mesma"}
        )

    monkeypatch.setattr(diretorio_entra.httpx, "get", get)
    with pytest.raises(DiretorioIndisponivel):
        _diretorio().membros()
    assert len(microsoft["graph"]) <= 3


def test_varias_requisicoes_ao_mesmo_tempo_leem_o_grupo_uma_vez(monkeypatch, microsoft):
    """Quando a lista vence, quem chega junto espera a primeira leitura, e não lê de novo."""
    import threading
    import time

    original = diretorio_entra.httpx.get

    def devagar(url, headers, timeout):
        time.sleep(0.05)
        return original(url, headers=headers, timeout=timeout)

    monkeypatch.setattr(diretorio_entra.httpx, "get", devagar)
    d = _diretorio()
    fios = [threading.Thread(target=d.membros) for _ in range(8)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert len(microsoft["token"]) == 1
    assert len(microsoft["graph"]) == 2  # as duas páginas, uma leitura só
