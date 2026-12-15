"""A tela de Acessos com o perfil pelo grupo do Entra (CA-292, CA-294)."""

# ruff: noqa: F401, F811

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel, Usuario
from app.configuracao import obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests.test_acesso_http import configuracao_real
from tests.test_administrar_acessos import cria_usuario, entra, sessao, versao

MODO = {
    "perfis_pelo_entra": True,
    "entra_grupo_superusuario_id": "g-super",
    "entra_grupo_owner_id": "g-owner",
    "entra_grupo_comum_id": "g-comum",
}

FRASE = "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."


def _cliente(sessao, ligado: bool) -> TestClient:
    limpar_todos()
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update=MODO if ligado else {}
    )
    return TestClient(app)


@pytest.fixture
def ligado(sessao):
    try:
        yield _cliente(sessao, True)
    finally:
        app.dependency_overrides.clear()
        limpar_todos()


@pytest.fixture
def desligado(sessao):
    try:
        yield _cliente(sessao, False)
    finally:
        app.dependency_overrides.clear()
        limpar_todos()


def _put(cliente, token, alvo, sessao, papel, **corpo):
    return cliente.put(
        f"/api/acessos/{alvo.id}",
        headers={"X-CSRF-Token": token},
        json={
            "papel": papel,
            "acesso_irrestrito": papel is not None,
            "versao_vista": (
                v.isoformat() if (v := versao(sessao, alvo)) is not None else None
            ),
            **corpo,
        },
    )


def test_ca292_mudar_o_perfil_pela_tela_e_409_com_a_frase_do_entra(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, sessao, "owner")
    assert resposta.status_code == 409
    assert FRASE in resposta.text


@pytest.mark.parametrize(("atual", "pedido"), [("comum", None), (None, "comum")])
def test_ca292_tirar_ou_dar_perfil_pela_tela_tambem_e_409(ligado, sessao, atual, pedido):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, atual, acesso_irrestrito=atual is not None)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, sessao, pedido)
    assert resposta.status_code == 409
    assert FRASE in resposta.text


def test_ca292_o_escopo_segue_editavel_com_o_mesmo_perfil(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=False)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, sessao, "comum", acesso_irrestrito=True)
    assert resposta.status_code == 204, resposta.text
    sessao.expire_all()
    conta = sessao.get(Usuario, alvo.id)
    assert conta.acesso_irrestrito is True
    assert sessao.get(Papel, conta.papel_id).codigo == "comum"


def test_ca292_a_lista_diz_que_o_perfil_nao_se_edita(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    entra(ligado, admin)
    linhas = ligado.get("/api/acessos").json()
    assert linhas and all(linha["pode_editar_perfil"] is False for linha in linhas)
    assert ligado.get("/api/eu").json()["perfis_pelo_entra"] is True


def test_ca294_com_o_modo_desligado_a_tela_muda_o_perfil_como_antes(desligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    token = entra(desligado, admin)
    resposta = _put(desligado, token, alvo, sessao, "owner")
    assert resposta.status_code == 204, resposta.text
    linhas = desligado.get("/api/acessos").json()
    assert all(linha["pode_editar_perfil"] is True for linha in linhas)
    assert desligado.get("/api/eu").json()["perfis_pelo_entra"] is False


def test_ca292_a_situacao_da_conta_segue_editavel_com_o_modo_ligado(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = ligado.patch(
        f"/api/acessos/{alvo.id}/situacao", headers={"X-CSRF-Token": token}, json={"ativo": False}
    )
    assert resposta.status_code == 204, resposta.text
    sessao.expire_all()
    assert sessao.get(Usuario, alvo.id).ativo is False


def test_ca292_perfil_de_conta_que_nao_existe_e_404_e_nao_409(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = ligado.put(
        f"/api/acessos/{uuid4()}",
        headers={"X-CSRF-Token": token},
        json={"papel": "owner", "acesso_irrestrito": True, "versao_vista": None},
    )
    assert resposta.status_code == 404, resposta.text
