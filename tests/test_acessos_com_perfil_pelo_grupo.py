"""A tela de Acessos com o perfil pelo grupo do Entra (CA-292, CA-293 e CA-294)."""

# ruff: noqa: F401, F811

import threading
import time
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.dependencias import obter_leitor_de_grupos
from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel, Usuario
from app.casos_de_uso import administrar_acessos
from app.casos_de_uso.aplicar_perfil_do_grupo import grupos_dos_perfis
from app.casos_de_uso.provisionar_usuario import pre_cadastrar
from app.configuracao import obter_configuracao
from app.dominio.erros import Conflito
from app.dominio.identidade import Papel as PapelAtual
from app.dominio.identidade import UsuarioAtual
from app.dominio.perfil_pelo_grupo import (
    FRASE_DA_CONTA_NAO_CLASSIFICADA,
    FRASE_DO_EXTERNO_PELO_TOKEN,
    FRASE_DO_EXTERNO_SUPERUSUARIO,
    FRASE_DO_PERFIL_PELO_ENTRA,
)
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests.test_acesso_http import configuracao_real
from tests.test_administrar_acessos import _engine, cria_usuario, entra, sessao, versao

MODO = {
    "perfis_pelo_entra": True,
    "entra_grupo_superusuario_id": "g-super",
    "entra_grupo_owner_id": "g-owner",
    "entra_grupo_comum_id": "g-comum",
    "dominios_de_parceiros": ["parceiro.com.br"],
    "dominios_da_aegea": ["aegea.com.br"],
}


class _GraphDoAdministrador:
    """Todos estão no grupo dos superusuários: a releitura mantém o perfil de quem pede."""

    def membros_dos_grupos(self, candidatos):  # noqa: ANN001
        class _Lista:
            lido_em = time.monotonic()

            def de(self, _oid):  # noqa: ANN001
                return ("g-super",)

        return _Lista()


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


def _interna(sessao, papel=None, **ajustes):
    """Conta interna já classificada pelo login: e-mail da casa, sem marca de convidado."""
    conta = cria_usuario(sessao, papel, convidado=False, **ajustes)
    conta.email = f"{conta.entra_object_id}@aegea.com.br"
    sessao.flush()
    return conta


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
    alvo = _interna(sessao, "comum", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, versao(sessao, alvo), papel="superusuario")
    assert resposta.status_code == 409, resposta.text
    assert resposta.json()["detalhe"] == FRASE_DO_PERFIL_PELO_ENTRA
    assert _codigo(sessao, alvo) == "comum"


def test_ca292_com_o_modo_ligado_tirar_o_perfil_tambem_e_409(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = _interna(sessao, "owner", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = _put(ligado, token, alvo, versao(sessao, alvo), papel=None)
    assert resposta.status_code == 409


def test_conta_ainda_nao_classificada_e_409_ate_o_primeiro_login(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao)  # convidado nulo: nunca entrou com o modo ligado
    token = entra(ligado, admin)
    resposta = _put(
        ligado, token, alvo, None, papel="comum", externo=True, expira_em=_prazo()
    )
    assert resposta.status_code == 409
    assert resposta.json()["detalhe"] == FRASE_DA_CONTA_NAO_CLASSIFICADA
    assert _codigo(sessao, alvo) is None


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
    """Quem é convidado vem do login: a tela não transforma a conta interna em externa."""
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = _interna(sessao)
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
    alvo = _interna(sessao, "comum", acesso_irrestrito=True)
    token = entra(ligado, admin)
    resposta = ligado.patch(
        f"/api/acessos/{alvo.id}/situacao", headers={"X-CSRF-Token": token}, json={"ativo": False}
    )
    assert resposta.status_code == 204, resposta.text


def test_reativar_conta_legada_com_o_modo_ligado_nao_da_perfil(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, ativo=False)
    token = entra(ligado, admin)
    resposta = ligado.patch(
        f"/api/acessos/{alvo.id}/situacao", headers={"X-CSRF-Token": token}, json={"ativo": True}
    )
    assert resposta.status_code == 204, resposta.text
    assert _codigo(sessao, alvo) is None


def test_mudar_so_o_escopo_da_conta_interna_com_o_modo_ligado_e_409(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = _interna(sessao, "comum", acesso_irrestrito=True)
    torre = sessao.scalar(text("select id from torre where ativo limit 1"))
    token = entra(ligado, admin)
    resposta = _put(
        ligado, token, alvo, versao(sessao, alvo), papel="comum", torres=[torre] if torre else []
    )
    assert resposta.status_code == 409
    assert _codigo(sessao, alvo) == "comum"


def test_pre_cadastro_com_o_modo_ligado_cria_a_conta_sem_perfil_e_sem_classificacao(sessao):
    sufixo = uuid4().hex[:8]
    criada = pre_cadastrar(
        sessao, entra_object_id=f"oid-{sufixo}", email=f"{sufixo}@aegea.com.br", nome="Pré"
    )
    conta = sessao.get(Usuario, criada)
    sessao.refresh(conta)
    assert (conta.papel_id, conta.convidado) == (None, None)


def test_ca292_a_lista_diz_de_onde_vem_o_perfil_e_quem_a_tela_edita(ligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    do_grupo = _interna(sessao, "owner", acesso_irrestrito=True)
    externo = cria_usuario(
        sessao,
        "comum",
        externo=True,
        convidado=True,
        acesso_expira_em=date.today() + timedelta(days=9),
        papel_concedido_por=admin.id,
    )
    legado = _interna(sessao, "owner", papel_concedido_por=admin.id)
    sem_perfil = _interna(sessao)
    nao_classificada = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    entra(ligado, admin)
    linhas = {linha["id"]: linha for linha in ligado.get("/api/acessos").json()}

    def campos(conta):
        linha = linhas[str(conta.id)]
        return (
            linha["origem_do_perfil"],
            linha["grupo_do_perfil"],
            linha["convidado"],
            linha["pode_editar_perfil"],
        )

    assert campos(do_grupo) == ("grupo", "Owner", False, False)
    assert campos(externo) == ("portal", None, True, True)
    assert campos(legado) == ("portal", None, False, False)
    assert campos(sem_perfil) == ("grupo", None, False, False)
    assert campos(nao_classificada) == ("sistema", None, None, False)


def test_ca294_com_o_modo_desligado_todo_perfil_vem_do_portal(desligado, sessao):
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    alvo = cria_usuario(sessao, "owner", acesso_irrestrito=True)
    entra(desligado, admin)
    linha = next(x for x in desligado.get("/api/acessos").json() if x["id"] == str(alvo.id))
    assert (linha["origem_do_perfil"], linha["grupo_do_perfil"]) == ("portal", None)
    assert linha["pode_editar_perfil"] is True


@pytest.mark.parametrize(("modo", "esperado"), [("ligado", True), ("desligado", False)])
def test_o_eu_diz_se_o_perfil_vem_do_entra(request, sessao, modo, esperado):
    cliente = request.getfixturevalue(modo)
    admin = cria_usuario(sessao, "superusuario", acesso_irrestrito=True)
    entra(cliente, admin)
    assert cliente.get("/api/eu").json()["perfis_pelo_entra"] is esperado


# -- a elegibilidade conferida com a linha travada ---------------------------------------


@pytest.fixture
def confirmadas():
    criadas: list = []
    yield criadas
    with _engine.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        for conta in criadas:
            c.execute(text("delete from usuario_auditoria where usuario_id = :a"), {"a": conta})
            c.execute(text("delete from usuario where id = :a"), {"a": conta})


def _confirmada(criadas, **colunas):
    with Session(bind=_engine) as s:
        conta = cria_usuario(s, **colunas)
        s.commit()
        criadas.append(conta.id)
        return conta.id


def test_o_put_confere_a_classificacao_com_a_conta_travada(confirmadas):
    """O login reclassifica a conta enquanto o PUT espera: o PUT confere o que o login gravou."""
    admin = _confirmada(confirmadas)
    alvo = _confirmada(confirmadas, convidado=True)
    solicitante = UsuarioAtual(
        id=admin,
        email="admin@exemplo.invalid",
        nome="Admin",
        papel=PapelAtual(codigo="superusuario", nome="Superusuário", administra_acessos=True),
    )
    modo = grupos_dos_perfis(configuracao_real().model_copy(update=MODO))
    resultado: dict = {}
    with _engine.connect() as login:
        t = login.begin()
        login.execute(
            text("update usuario set convidado = false, email = :e where id = :a"),
            {"a": alvo, "e": f"{alvo}@aegea.com.br"},
        )

        def put():
            with Session(bind=_engine) as s:
                try:
                    administrar_acessos.conceder(
                        s,
                        alvo=alvo,
                        concessao=administrar_acessos.Concessao(
                            papel="comum",
                            externo=True,
                            expira_em=date.today() + timedelta(days=30),
                            versao_vista=None,
                        ),
                        solicitante=solicitante,
                        modo=modo,
                    )
                    s.commit()
                    resultado["put"] = "concedeu"
                except Conflito as erro:
                    resultado["put"] = str(erro)

        thread = threading.Thread(target=put)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive(), "o PUT não esperou a linha travada pelo login"
        t.commit()
        thread.join(10)
    assert resultado["put"] == FRASE_DO_PERFIL_PELO_ENTRA
