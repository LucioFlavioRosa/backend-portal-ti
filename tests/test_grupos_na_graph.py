"""A leitura dos membros dos grupos dos perfis na Graph, com a Microsoft simulada.

Só `GroupMember.Read.All`: o portal lê os membros de cada grupo (como já lê o grupo do
portal) e guarda a lista por até 5 minutos, uma leitura por grupo na janela.
"""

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


def _membros(*oids: str) -> _Resposta:
    return _Resposta(200, {"value": [{"id": o, "displayName": o} for o in oids]})


def _url(grupo: str) -> str:
    return (
        f"{diretorio_entra.GRAPH}/groups/{grupo}/transitiveMembers/microsoft.graph.user"
        "?$select=id&$top=999"
    )


@pytest.fixture
def graph(monkeypatch):
    """Responde como a Graph: o token e uma página de membros por grupo."""
    pedidos: dict[str, list] = {"token": [], "grupos": []}
    paginas = {
        "g-super": _membros("oid-super"),
        "g-owner": _membros("OID-1", "oid-2"),
        "g-comum": _membros("oid-1", "oid-3"),
    }
    relogio = {"agora": 1000.0}

    def post(url, data=None, json=None, headers=None, timeout=None):
        pedidos["token"].append(data)
        return _Resposta(200, {"access_token": "token-da-graph", "expires_in": 3600})

    def get(url, headers, timeout):
        pedidos["grupos"].append((url, headers["Authorization"]))
        grupo = url.split("/groups/")[1].split("/")[0]
        return paginas[grupo]

    monkeypatch.setattr(identidade_azure, "token_para_troca", lambda: "asercao-do-conteiner")
    monkeypatch.setattr(diretorio_entra.httpx, "post", post)
    monkeypatch.setattr(diretorio_entra.httpx, "get", get)
    monkeypatch.setattr(diretorio_entra.time, "monotonic", lambda: relogio["agora"])
    return pedidos, paginas, relogio


CANDIDATOS = ("g-super", "g-owner", "g-comum")


def _leitor() -> DiretorioEntra:
    return DiretorioEntra(tenant_id="tenant", client_id="cliente")


def _grupos(leitor: DiretorioEntra, oid: str, candidatos) -> tuple[str, ...]:  # noqa: ANN001
    return leitor.membros_dos_grupos(candidatos).de(oid)


def test_ca291_le_os_membros_de_cada_grupo_so_com_groupmember_read_all(graph):
    pedidos, _, _ = graph
    assert _grupos(_leitor(), "oid-1", CANDIDATOS) == ("g-owner", "g-comum")
    assert [url for url, _ in pedidos["grupos"]] == [_url(g) for g in CANDIDATOS]
    assert all(autorizacao == "Bearer token-da-graph" for _, autorizacao in pedidos["grupos"])
    assert pedidos["token"][0]["grant_type"] == "client_credentials"
    assert "client_secret" not in pedidos["token"][0]


def test_ca291_uma_leitura_por_grupo_na_janela_nunca_uma_por_pedido(graph):
    pedidos, _, relogio = graph
    leitor = _leitor()
    _grupos(leitor, "oid-1", CANDIDATOS)
    relogio["agora"] += 299
    assert _grupos(leitor, "oid-2", CANDIDATOS) == ("g-owner",)
    assert _grupos(leitor, "oid-3", CANDIDATOS) == ("g-comum",)
    assert len(pedidos["grupos"]) == 3
    relogio["agora"] += 2
    _grupos(leitor, "oid-1", CANDIDATOS)
    assert len(pedidos["grupos"]) == 6


def test_ca291_quem_saiu_ou_foi_apagado_do_entra_nao_esta_em_grupo_nenhum(graph):
    assert _grupos(_leitor(), "oid-apagado", CANDIDATOS) == ()


def test_o_oid_e_o_grupo_se_comparam_sem_diferenca_de_caixa(graph):
    assert _grupos(_leitor(), "Oid-1", ("G-OWNER", "g-comum")) == ("g-owner", "g-comum")


def test_sem_grupos_para_perguntar_nao_chama_a_graph(graph):
    pedidos, _, _ = graph
    assert _grupos(_leitor(), "oid-1", ()) == ()
    assert pedidos["grupos"] == [] and pedidos["token"] == []


@pytest.mark.parametrize(
    "resposta",
    [_Resposta(403, {}), _Resposta(200, {"value": "x"}), _Resposta(200, {"value": [1]})],
)
def test_ca296_recusa_ou_resposta_estranha_vira_indisponivel(graph, resposta):
    _, paginas, _ = graph
    paginas["g-owner"] = resposta
    with pytest.raises(DiretorioIndisponivel):
        _grupos(_leitor(), "oid-1", CANDIDATOS)


def test_ca296_falha_de_rede_vira_indisponivel(graph, monkeypatch):
    def sem_rede(url, headers, timeout):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(diretorio_entra.httpx, "get", sem_rede)
    with pytest.raises(DiretorioIndisponivel):
        _grupos(_leitor(), "oid-1", CANDIDATOS)


def test_a_falha_de_um_grupo_nao_rele_o_outro_que_ainda_vale(graph):
    pedidos, paginas, relogio = graph
    leitor = _leitor()
    _grupos(leitor, "oid-1", ("g-owner",))
    paginas["g-comum"] = _Resposta(503, {})
    with pytest.raises(DiretorioIndisponivel):
        _grupos(leitor, "oid-1", ("g-owner", "g-comum"))
    paginas["g-comum"] = _membros("oid-1")
    relogio["agora"] += 31  # passa a janela curta da falha
    assert _grupos(leitor, "oid-1", ("g-owner", "g-comum")) == ("g-owner", "g-comum")
    assert [u for u, _ in pedidos["grupos"]].count(_url("g-owner")) == 1


@pytest.mark.parametrize(
    "membro", [{}, {"id": None}, {"id": 42}, {"id": ""}, {"id": "id com espaço"}]
)
def test_membro_sem_id_valido_torna_a_lista_inteira_indisponivel(graph, membro):
    _, paginas, _ = graph
    paginas["g-owner"] = _Resposta(200, {"value": [{"id": "oid-1"}, membro]})
    with pytest.raises(DiretorioIndisponivel):
        _grupos(_leitor(), "oid-1", CANDIDATOS)


def test_falha_numa_pagina_seguinte_torna_a_lista_inteira_indisponivel(graph):
    pedidos, paginas, _ = graph
    seguinte = f"{diretorio_entra.GRAPH}/groups/g-owner/pagina-2"
    primeira = _Resposta(200, {"value": [{"id": "oid-1"}], "@odata.nextLink": seguinte})
    respostas = {_url("g-owner"): primeira, seguinte: _Resposta(503, {})}

    def get(url, headers, timeout):
        pedidos["grupos"].append((url, headers["Authorization"]))
        if url in respostas:
            return respostas[url]
        return paginas[url.split("/groups/")[1].split("/")[0]]

    diretorio_entra.httpx.get = get
    leitor = _leitor()
    with pytest.raises(DiretorioIndisponivel):
        _grupos(leitor, "oid-1", ("g-owner",))
    # A metade lida não vira lista: nada ficou guardado como se fosse o grupo inteiro.
    with pytest.raises(DiretorioIndisponivel):
        _grupos(leitor, "oid-1", ("g-owner",))


def test_a_falha_fica_guardada_por_30_segundos_sem_chamar_a_graph_de_novo(graph):
    pedidos, paginas, relogio = graph
    paginas["g-owner"] = _Resposta(503, {})
    leitor = _leitor()
    for _ in range(3):
        with pytest.raises(DiretorioIndisponivel):
            _grupos(leitor, "oid-1", ("g-owner",))
    assert len(pedidos["grupos"]) == 1
    relogio["agora"] += 31
    paginas["g-owner"] = _membros("oid-1")
    assert _grupos(leitor, "oid-1", ("g-owner",)) == ("g-owner",)
    assert len(pedidos["grupos"]) == 2


def test_a_lista_diz_quando_o_grupo_mais_antigo_foi_lido(graph):
    _, _, relogio = graph
    leitor = _leitor()
    leitor.membros_dos_grupos(("g-owner",))
    relogio["agora"] += 100
    lista = leitor.membros_dos_grupos(CANDIDATOS)
    assert lista.lido_em == 1000.0
    assert lista.de("OID-1") == ("g-owner", "g-comum")


def test_a_leitura_de_um_grupo_nao_trava_a_de_outro_e_o_mesmo_grupo_e_lido_uma_vez(graph):
    """Sem trava global durante o HTTP; quem pede o mesmo grupo espera a mesma leitura."""
    import threading

    pedidos, paginas, _ = graph
    solta_o_owner = threading.Event()
    owner_comecou = threading.Event()
    get_original = diretorio_entra.httpx.get

    def get(url, headers, timeout):
        if "/groups/g-owner/" in url:
            owner_comecou.set()
            assert solta_o_owner.wait(5)
        return get_original(url, headers, timeout)

    diretorio_entra.httpx.get = get
    leitor = _leitor()
    leitores_do_owner = [
        threading.Thread(target=_grupos, args=(leitor, "oid-1", ("g-owner",))) for _ in range(3)
    ]
    for t in leitores_do_owner:
        t.start()
    assert owner_comecou.wait(5)
    # Com a leitura do Owner parada no meio, o Comum é lido.
    assert _grupos(leitor, "oid-1", ("g-comum",)) == ("g-comum",)
    solta_o_owner.set()
    for t in leitores_do_owner:
        t.join(5)
    assert [u for u, _ in pedidos["grupos"]].count(_url("g-owner")) == 1


def test_sem_grupo_do_portal_a_lista_de_membros_e_indisponivel(graph):
    with pytest.raises(DiretorioIndisponivel):
        _leitor().membros()
