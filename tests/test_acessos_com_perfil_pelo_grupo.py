"""A tela de Acessos com o perfil pelo grupo do Entra (CA-292, CA-293 e CA-294)."""

# ruff: noqa: F401, F811

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencias import obter_leitor_de_grupos
from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel, Usuario
from app.configuracao import obter_configuracao
from app.dominio.perfil_pelo_grupo import (
    FRASE_DO_EXTERNO_PELO_TOKEN,
    FRASE_DO_EXTERNO_SUPERUSUARIO,
    FRASE_DO_PERFIL_PELO_ENTRA,
)
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests.test_acesso_http import configuracao_real
from tests.test_administrar_acessos import cria_usuario, entra, sessao, versao

MODO = {
    "perfis_pelo_entra": True,
    "entra_grupo_superusuario_id": "g-super",
    "entra_grupo_owner_id": "g-owner",
    "entra_grupo_comum_id": "g-comum",
    "dominios_de_parceiros": ["parceiro.com.br"],
}


class _GraphDoAdministrador:
    """Quem pede está no grupo dos superusuários: a releitura mantém o perfil dele."""

    def grupos_de(self, oid, candidatos):  # noqa: ANN001
        return ("g-super",)


def _cliente(sessao, ligado: bool, **ajustes):
    limpar_todos()
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update={**MODO, **ajustes} if ligado else {}
    )
    app.dependency_overrides[obter_leitor_de_grupos] = lambda: (
        _GraphDoAdministrador() if ligado else None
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
def sem_parceiros(sessao):
    try:
        yield _cliente(sessao, True, dominios_de_parceiros=[])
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


def _put(cliente, token, alvo, versao_vista, **corpo):
    return cliente.put(
        f"/api/acessos/{alvo.id}",
        headers={"X-CSRF-Token": token},
        json={
            "acesso_irrestrito": False,
            "versao_vista": versao_vista.isoformat() if versao_vista else None,
            **corpo,
        },
    )


def _codigo(sessao, alvo):
    sessao.expire_all()
    u = sessao.get(Usuario, alvo.id)
    return sessao.get(Papel, u.papel_id).codigo if u.papel_id else None


def _prazo():
    return (date.today() + timedelta(days=30)).isoformat()


def test_ca292_com_o_modo_ligado_mudar_o_perfil_e_409(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, versao(sessao, alvo), papel="superusuario")
    assert resposta.status_code == 409, resposta.text
    assert resposta.json()["detalhe"] == FRASE_DO_PERFIL_PELO_ENTRA
    assert _codigo(sessao, alvo) == "comum"


def test_ca292_com_o_modo_ligado_tirar_o_perfil_tambem_e_409(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "owner", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, versao(sessao, alvo), papel=None)
    assert resposta.status_code == 409


def test_ca294_com_o_modo_desligado_mudar_o_perfil_continua_valendo(desligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    token = entra(desligado, admin)
    resposta = _put(desligado, token, alvo, versao(sessao, alvo), papel="owner")
    assert resposta.status_code == 204, resposta.text
    assert _codigo(sessao, alvo) == "owner"


def test_ca293_convidado_de_outro_dominio_recebe_perfil_e_prazo_pela_tela(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, convidado=True)  # e-mail @exemplo.invalid: não é de parceiro
    token = entra(ligado, admin)
    resposta = _put(
        ligado, token, alvo, None, papel="comum", externo=True, expira_em=_prazo()
    )
    assert resposta.status_code == 204, resposta.text
    assert _codigo(sessao, alvo) == "comum"

    revogar = _put(ligado, token, alvo, versao(sessao, alvo), papel=None)
    assert revogar.status_code == 204, revogar.text
    assert _codigo(sessao, alvo) is None


def test_ca292_conta_interna_pedida_como_externa_e_409(ligado, sessao):
    """Quem é externo vem do token: a tela não transforma a conta interna em externa."""
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao)
    token = entra(ligado, admin)
    resposta = _put(
        ligado, token, alvo, None, papel="comum", externo=True, expira_em=_prazo()
    )
    assert resposta.status_code == 409
    assert resposta.json()["detalhe"] == FRASE_DO_PERFIL_PELO_ENTRA
    assert _codigo(sessao, alvo) is None


def test_ca293_sem_parceiros_todo_convidado_vai_pelo_fluxo_manual(sem_parceiros, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, convidado=True)
    alvo.email = f"{alvo.entra_object_id}@parceiro.com.br"
    sessao.flush()
    token = entra(sem_parceiros, admin)
    resposta = _put(
        sem_parceiros, token, alvo, None, papel="owner", externo=True, expira_em=_prazo()
    )
    assert resposta.status_code == 204, resposta.text
    assert _codigo(sessao, alvo) == "owner"


def test_ca293_convidado_nao_recebe_superusuario_pela_tela(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, convidado=True)
    token = entra(ligado, admin)
    resposta = _put(
        ligado, token, alvo, None, papel="superusuario", externo=True, expira_em=_prazo()
    )
    assert resposta.status_code == 422
    assert resposta.json()["detalhe"] == FRASE_DO_EXTERNO_SUPERUSUARIO
    assert _codigo(sessao, alvo) is None


def test_ca293_a_tela_nao_desliga_a_marca_de_externo_do_convidado(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, convidado=True)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, None, papel="comum", externo=False)
    assert resposta.status_code == 422
    assert resposta.json()["detalhe"] == FRASE_DO_EXTERNO_PELO_TOKEN


def test_ca293_externo_de_dominio_parceiro_nao_recebe_perfil_pela_tela(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, convidado=True)
    alvo.email = f"{alvo.entra_object_id}@parceiro.com.br"
    sessao.flush()
    token = entra(ligado, admin)
    resposta = _put(
        ligado, token, alvo, None, papel="comum", externo=True, expira_em=_prazo()
    )
    assert resposta.status_code == 409


def test_ca292_desativar_a_conta_continua_valendo(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = ligado.patch(
        f"/api/acessos/{alvo.id}/situacao", headers={"X-CSRF-Token": token}, json={"ativo": False}
    )
    assert resposta.status_code == 204, resposta.text


def test_ca292_a_lista_diz_de_onde_vem_o_perfil(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    do_grupo = cria_usuario(sessao, "owner", acesso_irrestrito=True)
    externo = cria_usuario(
        sessao,
        "comum",
        externo=True,
        convidado=True,
        acesso_expira_em=date.today() + timedelta(days=9),
        papel_concedido_por=admin.id,
    )
    legado = cria_usuario(sessao, "owner", papel_concedido_por=admin.id)
    sem_perfil = cria_usuario(sessao)
    entra(ligado, admin)
    linhas = {linha["id"]: linha for linha in ligado.get("/api/acessos").json()}
    assert linhas[str(do_grupo.id)]["origem_do_perfil"] == "grupo"
    assert linhas[str(do_grupo.id)]["grupo_do_perfil"] == "Owner"
    assert linhas[str(externo.id)]["origem_do_perfil"] == "portal"
    assert linhas[str(externo.id)]["grupo_do_perfil"] is None
    assert linhas[str(externo.id)]["convidado"] is True
    assert linhas[str(legado.id)]["origem_do_perfil"] == "portal"
    assert linhas[str(legado.id)]["grupo_do_perfil"] is None
    assert linhas[str(legado.id)]["convidado"] is False
    assert linhas[str(sem_perfil.id)]["origem_do_perfil"] == "grupo"
    assert linhas[str(sem_perfil.id)]["grupo_do_perfil"] is None


def test_ca294_com_o_modo_desligado_todo_perfil_vem_do_portal(desligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "owner", acesso_irrestrito=True)
    entra(desligado, admin)
    linha = next(x for x in desligado.get("/api/acessos").json() if x["id"] == str(alvo.id))
    assert (linha["origem_do_perfil"], linha["grupo_do_perfil"]) == ("portal", None)


@pytest.mark.parametrize(("modo", "esperado"), [("ligado", True), ("desligado", False)])
def test_o_eu_diz_se_o_perfil_vem_do_entra(request, sessao, modo, esperado):
    cliente = request.getfixturevalue(modo)
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    entra(cliente, admin)
    assert cliente.get("/api/eu").json()["perfis_pelo_entra"] is esperado
