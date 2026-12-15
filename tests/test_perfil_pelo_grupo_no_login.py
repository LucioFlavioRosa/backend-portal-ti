"""O perfil pelo grupo do Entra, aplicado no login pelo token (CA-290, CA-291, CA-294, CA-296).

O callback roda de verdade, com a identidade simulada, como em `test_recusa_de_login.py`. Não
há Graph nem releitura: quem sai do grupo perde o perfil no próximo login.
CA-293 e CA-295 da versão larga da etapa caíram com a classificação de convidado.
"""

# ruff: noqa: F401, F811

import time
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api import acesso
from app.banco.tabelas_acesso import Papel, Usuario
from app.configuracao import obter_configuracao
from app.seguranca import sessao_assinada
from app.seguranca.oidc import Identidade
from main import app
from tests.test_acesso_http import SEGREDO, configuracao_real
from tests.test_recusa_de_login import _cache_limpo, _chamar_callback, _engine, cliente, marca

MODO = {
    "perfis_pelo_entra": True,
    "entra_grupo_superusuario_id": "g-super",
    "entra_grupo_owner_id": "g-owner",
    "entra_grupo_comum_id": "g-comum",
}


@pytest.fixture
def sessao(marca):
    """Commit de verdade, como em `test_recusa_de_login.py`; a limpeza leva a pessoa do Owner."""
    sessao = Session(bind=_engine, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.rollback()
        sessao.close()
        with _engine.begin() as limpeza:
            alvo = {"m": f"%{marca}%"}
            limpeza.execute(
                text(
                    "delete from acesso_log where email_tentado like :m "
                    "or usuario_id in (select id from usuario where email like :m)"
                ),
                alvo,
            )
            limpeza.execute(
                text(
                    "delete from usuario_escopo where usuario_id in "
                    "(select id from usuario where email like :m)"
                ),
                alvo,
            )
            limpeza.execute(
                text(
                    "delete from usuario_auditoria where usuario_id in "
                    "(select id from usuario where email like :m)"
                ),
                alvo,
            )
            limpeza.execute(text("delete from pessoa where email like :m"), alvo)
            limpeza.execute(text("delete from usuario where email like :m"), alvo)


def _configurar(**ajustes) -> None:
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update=ajustes
    )


@pytest.fixture
def ligado(cliente):
    _configurar(**MODO)
    return cliente


def _identidade(marca, *, grupos=(), excesso=False):
    return Identidade(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"p{uuid4().hex[:6]}.{marca}@aegea.com.br",
        nome="Pessoa do Grupo",
        grupos=tuple(grupos),
        grupos_em_excesso=excesso,
    )


def _de_novo(identidade, **troca):
    """A mesma conta num novo login, com outro token."""
    campos = {
        "entra_object_id": identidade.entra_object_id,
        "email": identidade.email,
        "nome": identidade.nome,
        "grupos": identidade.grupos,
    }
    return Identidade(**{**campos, **troca})


def _conta(sessao, email) -> Usuario:
    sessao.expire_all()
    return sessao.scalars(select(Usuario).where(Usuario.email == email)).one()


def _papel(sessao, email) -> str | None:
    conta = _conta(sessao, email)
    return sessao.get(Papel, conta.papel_id).codigo if conta.papel_id else None


def _erro(resposta) -> str | None:
    local = resposta.headers["location"]
    return local.split("erro=")[1] if "erro=" in local else None


def _ultimo_resultado(sessao, email) -> str:
    return sessao.execute(
        text(
            "select resultado from acesso_log where email_tentado = :e "
            "order by ocorrido_em desc limit 1"
        ),
        {"e": email},
    ).scalar()


def _cookie_do_login(cliente) -> str:
    return cliente.cookies.get(sessao_assinada.NOME_DO_COOKIE)


def _com_o_cookie(cliente, valor: str) -> None:
    """Troca o cookie de sessão: `set` com o nome repetido deixaria o do login valendo."""
    cliente.cookies.delete(sessao_assinada.NOME_DO_COOKIE)
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, valor)


@pytest.mark.parametrize(
    ("grupos", "esperado"),
    [
        (("g-comum",), "comum"),
        (("g-comum", "g-owner", "outro"), "owner"),
        (("g-owner", "g-super", "g-comum"), "superusuario"),
    ],
)
def test_ca290_o_login_aplica_o_maior_perfil_dos_grupos(
    ligado, sessao, marca, monkeypatch, grupos, esperado
):
    identidade = _identidade(marca, grupos=grupos)
    resposta = _chamar_callback(ligado, monkeypatch, identidade)
    assert resposta.status_code == 303 and _erro(resposta) is None
    assert _papel(sessao, identidade.email) == esperado
    assert _conta(sessao, identidade.email).papel_concedido_por is None
    assert ligado.get("/api/eu").json()["papel"]["codigo"] == esperado


def test_ca290_sem_nenhum_dos_tres_grupos_nao_ha_acesso(ligado, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("outro",))
    resposta = _chamar_callback(ligado, monkeypatch, identidade)
    assert _erro(resposta) == "sem_grupo_do_portal"
    assert _papel(sessao, identidade.email) is None
    assert _ultimo_resultado(sessao, identidade.email) == "negado_sem_papel"
    assert sessao_assinada.NOME_DO_COOKIE not in ligado.cookies


def test_ca290_o_grupo_do_portal_antigo_nao_da_perfil_com_o_modo_ligado(
    ligado, sessao, marca, monkeypatch
):
    _configurar(**MODO, entra_grupo_id="g-portal")
    identidade = _identidade(marca, grupos=("g-portal",))
    resposta = _chamar_callback(ligado, monkeypatch, identidade)
    assert _erro(resposta) == "sem_grupo_do_portal"
    assert _papel(sessao, identidade.email) is None


def test_ca290_o_superusuario_inicial_deixa_de_valer_com_o_modo_ligado(
    ligado, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=())
    _configurar(**MODO, superusuario_inicial_email=identidade.email)
    resposta = _chamar_callback(ligado, monkeypatch, identidade)
    assert _erro(resposta) == "sem_grupo_do_portal"
    assert _papel(sessao, identidade.email) is None


def test_ca291_quem_muda_de_grupo_tem_o_perfil_trocado_no_proximo_login(
    ligado, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-owner",))
    _chamar_callback(ligado, monkeypatch, identidade)
    assert _papel(sessao, identidade.email) == "owner"
    _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=("g-super",)))
    assert _papel(sessao, identidade.email) == "superusuario"
    _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=("g-comum",)))
    assert _papel(sessao, identidade.email) == "comum"


def test_ca291_o_superusuario_que_perde_o_grupo_tem_o_cookie_antigo_recusado(
    ligado, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-super",))
    _chamar_callback(ligado, monkeypatch, identidade)
    antigo = _cookie_do_login(ligado)
    assert ligado.get("/api/eu").json()["papel"]["codigo"] == "superusuario"
    time.sleep(0.01)

    _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=("g-comum",)))
    novo = _cookie_do_login(ligado)
    assert novo != antigo
    assert ligado.get("/api/eu").json()["papel"]["codigo"] == "comum"

    _com_o_cookie(ligado, antigo)
    assert ligado.get("/api/eu").status_code == 401


def test_ca291_quem_sai_de_todos_os_grupos_perde_o_perfil_e_o_cookie_antigo(
    ligado, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-super",))
    _chamar_callback(ligado, monkeypatch, identidade)
    antigo = _cookie_do_login(ligado)
    time.sleep(0.01)

    resposta = _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=()))
    assert _erro(resposta) == "sem_grupo_do_portal"
    conta = _conta(sessao, identidade.email)
    assert conta.papel_id is None

    _com_o_cookie(ligado, antigo)
    assert ligado.get("/api/eu").status_code == 401


def test_ca291_o_login_sem_mudanca_de_perfil_nao_derruba_a_sessao_aberta(
    ligado, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-owner",))
    _chamar_callback(ligado, monkeypatch, identidade)
    aberta = _cookie_do_login(ligado)
    time.sleep(0.01)

    _chamar_callback(ligado, monkeypatch, identidade)
    _com_o_cookie(ligado, aberta)
    assert ligado.get("/api/eu").status_code == 200


def test_ca291_a_troca_de_perfil_fica_na_trilha_de_auditoria(ligado, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("g-owner",))
    _chamar_callback(ligado, monkeypatch, identidade)
    _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=("g-comum",)))
    conta = _conta(sessao, identidade.email)
    linhas = sessao.execute(
        text(
            "select concedido_por, valor_anterior, valor_novo from usuario_auditoria "
            "where usuario_id = :u and campo = 'papel_id' order by id"
        ),
        {"u": conta.id},
    ).all()
    assert [(de, para) for _, de, para in linhas][0][0] is None
    assert len(linhas) == 2  # nenhum -> owner -> comum
    assert all(autor is None for autor, _, _ in linhas)
    assert _ultimo_resultado(sessao, identidade.email) == "sucesso"


@pytest.mark.parametrize(
    "token",
    [
        {"excesso": True},
        {"excesso": True, "grupos": ("g-super",)},
    ],
)
def test_ca296_token_sem_a_lista_de_grupos_nao_da_acesso(
    ligado, sessao, marca, monkeypatch, token
):
    identidade = _identidade(marca, **token)
    resposta = _chamar_callback(ligado, monkeypatch, identidade)
    assert _erro(resposta) == "sem_grupo_do_portal"
    assert _papel(sessao, identidade.email) is None


def test_ca296_o_excesso_tira_o_perfil_de_quem_ja_tinha(ligado, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("g-super",))
    _chamar_callback(ligado, monkeypatch, identidade)
    resposta = _chamar_callback(
        ligado, monkeypatch, _de_novo(identidade, grupos=(), grupos_em_excesso=True)
    )
    assert _erro(resposta) == "sem_grupo_do_portal"
    assert _papel(sessao, identidade.email) is None


def test_ca296_quem_perde_o_grupo_por_overage_e_volta_segue_restrito_a_torre(
    ligado, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-comum",))
    _chamar_callback(ligado, monkeypatch, identidade)
    conta = _conta(sessao, identidade.email)
    sessao.execute(
        text("update usuario set acesso_irrestrito = false where id = :u"), {"u": conta.id}
    )
    sessao.execute(
        text(
            "insert into usuario_escopo (usuario_id, dimensao, valor) "
            "values (:u, 'torre', 'Dados')"
        ),
        {"u": conta.id},
    )
    sessao.commit()

    _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=(), grupos_em_excesso=True))
    assert _papel(sessao, identidade.email) is None
    _chamar_callback(ligado, monkeypatch, _de_novo(identidade, grupos=("g-comum",)))

    conta = _conta(sessao, identidade.email)
    assert _papel(sessao, identidade.email) == "comum"
    assert conta.acesso_irrestrito is False
    assert sessao.execute(
        text("select valor from usuario_escopo where usuario_id = :u"), {"u": conta.id}
    ).scalars().all() == ["Dados"]


def test_ca294_com_o_modo_desligado_o_grupo_do_token_nao_decide_o_perfil(
    cliente, sessao, marca, monkeypatch
):
    _configurar(**{**MODO, "perfis_pelo_entra": False})
    identidade = _identidade(marca, grupos=("g-super",))
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert _erro(resposta) == "acesso_nao_liberado"
    assert _papel(sessao, identidade.email) is None


def test_ca294_com_o_modo_desligado_o_perfil_dado_pela_tela_nao_e_tocado(
    cliente, sessao, marca, monkeypatch
):
    _configurar(**{**MODO, "perfis_pelo_entra": False})
    identidade = _identidade(marca, grupos=())
    _chamar_callback(cliente, monkeypatch, identidade)
    conta = _conta(sessao, identidade.email)
    sessao.execute(
        text("select conceder_acesso(:alvo, :quem, 'comum', true, false, null, '{}', null)"),
        {"alvo": conta.id, "quem": _administrador(sessao, marca)},
    )
    sessao.commit()
    sessao.expire_all()  # a concessão foi por SQL; o login relê a conta
    _chamar_callback(cliente, monkeypatch, _de_novo(identidade, grupos=("g-super",)))
    assert _papel(sessao, identidade.email) == "comum"
    assert cliente.get("/api/eu").status_code == 200


def _administrador(sessao, marca):
    """Uma conta que administra, só para a concessão da tela do teste anterior."""
    papel = sessao.scalars(select(Papel).where(Papel.codigo == "superusuario")).one()
    admin = Usuario(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"admin.{marca}@aegea.com.br",
        nome="Admin",
        papel_id=papel.id,
        acesso_irrestrito=True,
    )
    sessao.add(admin)
    sessao.flush()
    return admin.id


def test_ca290_quem_esta_no_grupo_entra_mesmo_com_prazo_vencido_e_marca_de_externo_antigos(
    ligado, sessao, marca, monkeypatch
):
    """O grupo é a única fonte de acesso: o prazo e a marca que uma concessão antiga deixou caem."""
    identidade = _identidade(marca, grupos=("g-comum",))
    papel = sessao.scalars(select(Papel).where(Papel.codigo == "comum")).one()
    sessao.add(
        Usuario(
            entra_object_id=identidade.entra_object_id,
            email=identidade.email,
            nome=identidade.nome,
            papel_id=papel.id,
            acesso_irrestrito=True,
            externo=True,
            acesso_expira_em=date.today() - timedelta(days=30),
        )
    )
    sessao.commit()

    resposta = _chamar_callback(ligado, monkeypatch, identidade)

    assert resposta.status_code == 303 and _erro(resposta) is None
    assert ligado.get("/api/eu").status_code == 200
    conta = _conta(sessao, identidade.email)
    assert conta.acesso_expira_em is None and conta.externo is False


def test_ca291_o_cache_de_autorizacao_e_esquecido_depois_do_commit(
    ligado, sessao, marca, monkeypatch
):
    """Esquecer antes do commit deixa uma requisição em andamento reabastecer o perfil antigo."""
    eventos: list[str] = []
    commit = sessao.commit
    monkeypatch.setattr(sessao, "commit", lambda: (eventos.append("commit"), commit())[1])
    esquecer = acesso.esquecer_em_todos
    monkeypatch.setattr(
        acesso, "esquecer_em_todos", lambda uid: (eventos.append("esquecer"), esquecer(uid))[1]
    )

    _chamar_callback(ligado, monkeypatch, _identidade(marca, grupos=("g-comum",)))

    ultimo_commit = max(i for i, e in enumerate(eventos) if e == "commit")
    assert "esquecer" in eventos[ultimo_commit:]
