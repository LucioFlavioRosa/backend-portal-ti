"""A leitura dos grupos de uma pessoa na Graph (GRP, CA-291 e CA-296), com a Microsoft simulada."""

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
def graph(monkeypatch):
    """Responde como a Graph: o token, o `checkMemberGroups` e o usuário."""
    pedidos: dict[str, list] = {"token": [], "grupos": [], "usuario": []}
    respostas = {
        "grupos": _Resposta(200, {"value": ["g-owner"]}),
        "usuario": _Resposta(200, {"userType": "Member", "userPrincipalName": "a@aegea.com.br"}),
    }

    def post(url, data=None, json=None, headers=None, timeout=None):
        if url.endswith("/oauth2/v2.0/token"):
            pedidos["token"].append(data)
            return _Resposta(200, {"access_token": "token-da-graph", "expires_in": 3600})
        pedidos["grupos"].append((url, json, headers["Authorization"]))
        return respostas["grupos"]

    def get(url, headers, timeout):
        pedidos["usuario"].append((url, headers["Authorization"]))
        return respostas["usuario"]

    monkeypatch.setattr(identidade_azure, "token_para_troca", lambda: "asercao-do-conteiner")
    monkeypatch.setattr(diretorio_entra.httpx, "post", post)
    monkeypatch.setattr(diretorio_entra.httpx, "get", get)
    return pedidos, respostas


def _leitor() -> DiretorioEntra:
    return DiretorioEntra(tenant_id="tenant", client_id="cliente")


def test_ca291_pergunta_so_pelos_grupos_dos_perfis(graph):
    pedidos, _ = graph
    grupos = _leitor().grupos_de("oid-1", ("g-super", "g-owner", "g-comum"))
    assert grupos == ("g-owner",)
    [(url, corpo, autorizacao)] = pedidos["grupos"]
    assert url == f"{diretorio_entra.GRAPH}/users/oid-1/checkMemberGroups"
    assert corpo == {"groupIds": ["g-super", "g-owner", "g-comum"]}
    assert autorizacao == "Bearer token-da-graph"
    assert "client_secret" not in pedidos["token"][0]


def test_grupo_que_nao_foi_perguntado_nao_entra(graph):
    _, respostas = graph
    respostas["grupos"] = _Resposta(200, {"value": ["g-owner", "intruso"]})
    assert _leitor().grupos_de("oid-1", ("g-owner",)) == ("g-owner",)


def test_sem_grupos_para_perguntar_nao_chama_a_graph(graph):
    pedidos, _ = graph
    assert _leitor().grupos_de("oid-1", ()) == ()
    assert pedidos["grupos"] == [] and pedidos["token"] == []


def test_o_oid_vai_escapado_no_endereco(graph):
    pedidos, _ = graph
    _leitor().grupos_de("../groups/x?y", ("g-owner",))
    escapado = "..%2Fgroups%2Fx%3Fy"
    assert pedidos["grupos"][0][0] == f"{diretorio_entra.GRAPH}/users/{escapado}/checkMemberGroups"


@pytest.mark.parametrize(
    ("corpo", "convidado"),
    [
        ({"userType": "Guest", "userPrincipalName": "a_x.com#EXT#@aegea.onmicrosoft.com"}, True),
        ({"userType": "Member", "userPrincipalName": "a_x.com#EXT#@aegea.onmicrosoft.com"}, True),
        ({"userType": "Member", "userPrincipalName": "a@aegea.com.br"}, False),
    ],
)
def test_convidado_pelo_tipo_ou_pelo_upn(graph, corpo, convidado):
    pedidos, respostas = graph
    respostas["usuario"] = _Resposta(200, corpo)
    assert _leitor().convidado("oid-1") is convidado
    assert pedidos["usuario"][0][0] == (
        f"{diretorio_entra.GRAPH}/users/oid-1?$select=userType,userPrincipalName"
    )


@pytest.mark.parametrize(
    "resposta",
    [_Resposta(403, {}), _Resposta(200, {"value": "x"}), _Resposta(200, {"value": [1]})],
)
def test_ca296_recusa_ou_resposta_estranha_vira_indisponivel(graph, resposta):
    _, respostas = graph
    respostas["grupos"] = resposta
    with pytest.raises(DiretorioIndisponivel):
        _leitor().grupos_de("oid-1", ("g-owner",))


def test_ca296_falha_de_rede_vira_indisponivel(graph, monkeypatch):
    def sem_rede(url, headers, timeout):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(diretorio_entra.httpx, "get", sem_rede)
    with pytest.raises(DiretorioIndisponivel):
        _leitor().convidado("oid-1")


def test_sem_grupo_do_portal_a_lista_de_membros_e_indisponivel(graph):
    with pytest.raises(DiretorioIndisponivel):
        _leitor().membros()
