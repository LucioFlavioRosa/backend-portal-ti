"""O perfil pelo grupo do Entra no login e na releitura de 5 minutos.

O callback roda de verdade, com a identidade simulada, como em `test_ajustes_pos_teste_acessos.py`;
a Graph é falsa, como em `test_diretorio_entra.py`.
"""

# ruff: noqa: F401, F811

import logging
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.dependencias import obter_leitor_de_grupos
from app.banco.tabelas_acesso import Papel, Usuario
from app.casos_de_uso import aplicar_perfil_do_grupo
from app.casos_de_uso.aplicar_perfil_do_grupo import LoginPeloGrupo
from app.casos_de_uso.provisionar_usuario import provisionar
from app.configuracao import obter_configuracao
from app.dominio.identidade import Perfil
from app.dominio.perfil_pelo_grupo import PerfilDoGrupo
from app.seguranca import diretorio_entra
from app.seguranca.cache_de_autorizacao import limpar_todos
from app.seguranca.diretorio_entra import DiretorioIndisponivel
from app.seguranca.oidc import Identidade
from main import app
from tests.test_acesso_http import configuracao_real
from tests.test_recusa_de_login import _cache_limpo, _chamar_callback, _engine, cliente, marca

MODO = {
    "perfis_pelo_entra": True,
    "entra_grupo_superusuario_id": "g-super",
    "entra_grupo_owner_id": "g-owner",
    "entra_grupo_comum_id": "g-comum",
    "dominios_de_parceiros": ["parceiro.com.br"],
}


class _GraphFalsa:
    """Responde os grupos e o tipo da pessoa; `fora` simula a Graph fora do ar."""

    def __init__(self) -> None:
        self.grupos: set[str] = set()
        self.fora = False
        self.chamadas: list[tuple[str, str]] = []

    def grupos_de(self, oid, candidatos):  # noqa: ANN001
        self.chamadas.append(("grupos", oid))
        if self.fora:
            raise DiretorioIndisponivel("Graph fora do ar (simulada).")
        return tuple(g for g in candidatos if g in self.grupos)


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
            limpeza.execute(text("set local session_replication_role = replica"))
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
                    "delete from usuario_auditoria where usuario_id in "
                    "(select id from usuario where email like :m)"
                ),
                alvo,
            )
            limpeza.execute(text("delete from pessoa where email like :m"), alvo)
            limpeza.execute(text("delete from usuario where email like :m"), alvo)


@pytest.fixture
def graph(cliente):
    falsa = _GraphFalsa()
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update=MODO
    )
    app.dependency_overrides[obter_leitor_de_grupos] = lambda: falsa
    return falsa


def _identidade(marca, *, grupos=(), externo=False, dominio="aegea.com.br", excesso=False):
    return Identidade(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"p{uuid4().hex[:6]}.{marca}@{dominio}",
        nome="Pessoa do Grupo",
        grupos=tuple(grupos),
        externo=externo,
        grupos_em_excesso=excesso,
    )


def _papel(sessao, email) -> str | None:
    sessao.expire_all()
    u = sessao.scalars(select(Usuario).where(Usuario.email == email)).first()
    return sessao.get(Papel, u.papel_id).codigo if u and u.papel_id else None


def _erro(resposta) -> str | None:
    local = resposta.headers["location"]
    return local.split("erro=")[1] if "erro=" in local else None


def test_ca290_o_login_aplica_o_maior_perfil_dos_grupos(graph, cliente, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("g-comum", "g-owner", "outro"))
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert resposta.status_code == 303 and _erro(resposta) is None
    assert _papel(sessao, identidade.email) == "owner"
    assert graph.chamadas == []  # a lista veio no token


def test_ca290_sem_grupo_entra_no_sso_mas_fica_sem_perfil(
    graph, cliente, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("outro",))
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert _erro(resposta) == "acesso_nao_liberado"
    assert _papel(sessao, identidade.email) is None
    resultado = sessao.execute(
        text("select resultado from acesso_log where email_tentado = :e"), {"e": identidade.email}
    ).scalar()
    assert resultado == "negado_sem_papel"


def test_ca290_cada_login_reaplica_o_perfil_do_grupo(graph, cliente, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("g-comum",))
    _chamar_callback(cliente, monkeypatch, identidade)
    assert _papel(sessao, identidade.email) == "comum"
    promovida = Identidade(
        entra_object_id=identidade.entra_object_id,
        email=identidade.email,
        nome=identidade.nome,
        grupos=("g-super",),
    )
    _chamar_callback(cliente, monkeypatch, promovida)
    assert _papel(sessao, identidade.email) == "superusuario"


def test_ca293_externo_de_dominio_parceiro_recebe_o_perfil_do_grupo(
    graph, cliente, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-owner",), externo=True, dominio="parceiro.com.br")
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert _erro(resposta) is None
    assert _papel(sessao, identidade.email) == "owner"


def test_ca293_externo_de_outro_dominio_fica_sem_perfil(graph, cliente, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("g-super",), externo=True, dominio="outra.com")
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert _erro(resposta) == "acesso_nao_liberado"
    assert _papel(sessao, identidade.email) is None


def test_ca296_overage_os_grupos_vem_da_graph(graph, cliente, sessao, marca, monkeypatch):
    graph.grupos = {"g-owner"}
    identidade = _identidade(marca, excesso=True)
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert _erro(resposta) is None
    assert _papel(sessao, identidade.email) == "owner"
    assert graph.chamadas == [("grupos", identidade.entra_object_id)]


def test_ca296_overage_com_a_graph_fora_vale_o_ultimo_perfil(
    graph, cliente, sessao, marca, monkeypatch, caplog
):
    identidade = _identidade(marca, grupos=("g-comum",))
    _chamar_callback(cliente, monkeypatch, identidade)
    graph.fora = True
    em_excesso = Identidade(
        entra_object_id=identidade.entra_object_id,
        email=identidade.email,
        nome=identidade.nome,
        grupos_em_excesso=True,
    )
    with caplog.at_level(logging.WARNING):
        resposta = _chamar_callback(cliente, monkeypatch, em_excesso)
    assert _erro(resposta) is None
    assert _papel(sessao, identidade.email) == "comum"
    assert "vale o último perfil" in caplog.text


def test_ca291_quem_sai_do_grupo_perde_o_perfil_sem_novo_login(
    graph, cliente, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-comum",))
    graph.grupos = {"g-comum"}
    _chamar_callback(cliente, monkeypatch, identidade)
    assert cliente.get("/api/eu").json()["papel"]["codigo"] == "comum"
    graph.chamadas.clear()

    graph.grupos = set()  # tirado do grupo no Entra
    assert cliente.get("/api/eu").status_code == 200  # dentro dos 5 minutos, vale o cache
    assert graph.chamadas == []

    limpar_todos()  # passam os 5 minutos (`AUTORIZACAO_CACHE_SEGUNDOS`)
    resposta = cliente.get("/api/eu")
    assert resposta.status_code == 403
    assert _papel(sessao, identidade.email) is None
    campos = sessao.execute(
        text(
            "select a.campo from usuario_auditoria a join usuario u on u.id = a.usuario_id "
            "where u.email = :e order by a.id"
        ),
        {"e": identidade.email},
    ).scalars().all()
    assert campos.count("papel_id") == 2  # o grupo deu e o grupo tirou, na trilha


def test_ca291_quem_entra_num_grupo_maior_ganha_o_perfil_na_releitura(
    graph, cliente, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-comum",))
    _chamar_callback(cliente, monkeypatch, identidade)
    graph.grupos = {"g-comum", "g-owner"}
    limpar_todos()
    assert cliente.get("/api/eu").json()["papel"]["codigo"] == "owner"


def test_ca291_quem_volta_ao_grupo_ganha_o_perfil_na_releitura(
    graph, cliente, sessao, marca, monkeypatch
):
    """A releitura usa a mesma regra do login, com a marca de convidado que o login gravou."""
    identidade = _identidade(marca, grupos=("g-comum",))
    _chamar_callback(cliente, monkeypatch, identidade)
    limpar_todos()
    assert cliente.get("/api/eu").status_code == 403  # a Graph diz: sem grupo
    graph.grupos = {"g-comum"}
    limpar_todos()
    assert cliente.get("/api/eu").json()["papel"]["codigo"] == "comum"


def test_o_login_grava_a_marca_de_convidado_do_token(graph, cliente, sessao, marca, monkeypatch):
    identidade = _identidade(marca, grupos=("g-owner",), externo=True, dominio="parceiro.com.br")
    _chamar_callback(cliente, monkeypatch, identidade)
    sessao.expire_all()
    conta = sessao.scalars(select(Usuario).where(Usuario.email == identidade.email)).one()
    assert (conta.convidado, conta.externo, conta.acesso_expira_em) == (True, False, None)


def test_ca293_parceiro_que_deixa_a_lista_perde_o_perfil_do_grupo_na_releitura(
    graph, cliente, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-owner",), externo=True, dominio="parceiro.com.br")
    graph.grupos = {"g-owner"}
    _chamar_callback(cliente, monkeypatch, identidade)
    assert cliente.get("/api/eu").json()["papel"]["codigo"] == "owner"
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update={**MODO, "dominios_de_parceiros": []}
    )
    limpar_todos()
    assert cliente.get("/api/eu").status_code == 403
    assert _papel(sessao, identidade.email) is None


def test_ca293_a_releitura_nao_mexe_no_externo_do_fluxo_manual(
    graph, cliente, sessao, marca, monkeypatch
):
    identidade = _identidade(marca, grupos=("g-super",), externo=True, dominio="outra.com")
    _chamar_callback(cliente, monkeypatch, identidade)
    sessao.execute(
        text(
            "update usuario set papel_id = (select id from papel where codigo = 'comum'), "
            "papel_concedido_por = id, externo = true, acesso_expira_em = current_date + 30 "
            "where email = :e"
        ),
        {"e": identidade.email},
    )
    sessao.commit()
    _chamar_callback(cliente, monkeypatch, identidade)  # o login não decide: fica o manual
    limpar_todos()
    assert cliente.get("/api/eu").json()["papel"]["codigo"] == "comum"
    assert graph.chamadas == []


def test_ca296_releitura_com_a_graph_fora_mantem_o_perfil_e_registra(
    graph, cliente, sessao, marca, monkeypatch, caplog
):
    identidade = _identidade(marca, grupos=("g-comum",))
    _chamar_callback(cliente, monkeypatch, identidade)
    graph.fora = True
    limpar_todos()
    with caplog.at_level(logging.WARNING):
        resposta = cliente.get("/api/eu")
    assert resposta.status_code == 200 and resposta.json()["papel"]["codigo"] == "comum"
    assert "vale o último perfil" in caplog.text


def test_ca294_modo_desligado_nao_chama_a_graph(cliente, sessao, marca, monkeypatch):
    def proibido(*_a, **_k):  # noqa: ANN002, ANN003
        raise AssertionError("chamou a Graph com o modo desligado")

    monkeypatch.setattr(diretorio_entra.httpx, "get", proibido)
    monkeypatch.setattr(diretorio_entra.httpx, "post", proibido)
    assert obter_leitor_de_grupos(configuracao_real()) is None
    identidade = Identidade(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"desligado.{marca}@aegea.com.br",
        nome="Modo desligado",
        grupos=("g-super",),
        grupos_em_excesso=True,
    )
    resposta = _chamar_callback(cliente, monkeypatch, identidade)
    assert _erro(resposta) == "acesso_nao_liberado"
    assert _papel(sessao, identidade.email) is None


def test_a4_com_o_modo_ligado_o_superusuario_inicial_nao_vale():
    with _engine.connect() as conexao:
        transacao = conexao.begin()
        try:
            s = Session(bind=conexao)
            email = f"inicial.{uuid4().hex[:8]}@exemplo.invalid"
            s.execute(text("delete from superusuario_inicial"))
            s.execute(text("insert into superusuario_inicial (email) values (:e)"), {"e": email})
            s.execute(
                text(
                    "update usuario set papel_id = (select id from papel where codigo = 'comum') "
                    "where papel_id = (select id from papel where codigo = 'superusuario')"
                )
            )
            usuario = provisionar(
                s,
                entra_object_id=f"oid-{uuid4().hex}",
                email=email,
                nome="Inicial",
                superusuario_inicial_email=email,
                pelo_grupo=LoginPeloGrupo(PerfilDoGrupo(segue_o_grupo=True), convidado=False),
            )
            assert usuario.papel is None
        finally:
            transacao.rollback()


def test_ca295_o_grupo_nao_rebaixa_o_ultimo_superusuario_e_registra(caplog):
    with _engine.connect() as conexao:
        transacao = conexao.begin()
        try:
            s = Session(bind=conexao)
            s.execute(
                text(
                    "update usuario set papel_id = (select id from papel where codigo = 'comum') "
                    "where papel_id = (select id from papel where codigo = 'superusuario')"
                )
            )
            registro = Usuario(
                entra_object_id=f"oid-{uuid4().hex}",
                email=f"ultimo.{uuid4().hex[:8]}@exemplo.invalid",
                nome="Último",
            )
            s.add(registro)
            s.flush()
            aplicar_perfil_do_grupo.aplicar(
                s, registro, LoginPeloGrupo(PerfilDoGrupo(True, Perfil.SUPERUSUARIO), False)
            )
            with caplog.at_level(logging.WARNING):
                mudou = aplicar_perfil_do_grupo.aplicar(
                    s, registro, LoginPeloGrupo(PerfilDoGrupo(True), False)
                )
            assert mudou is False
            assert s.get(Papel, registro.papel_id).codigo == "superusuario"
            assert "mantido" in caplog.text
        finally:
            transacao.rollback()
