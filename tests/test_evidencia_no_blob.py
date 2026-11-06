"""Upload e download pela API, com permissão a cada pedido, contra o Azurite."""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.armazenamento import blob
from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import AtivoEvento, Evidencia
from app.configuracao import Configuracao, obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
AZURITE = os.environ.get("BLOB_URL_TESTE", "")
PDF = b"%PDF-1.7 conteudo de teste"
PROFUNDA = ["sim", "sim", "sim", "nao"]

precisa_do_azurite = pytest.mark.skipif(not AZURITE, reason="BLOB_URL_TESTE não definido")


@pytest.fixture
def sessao():
    conexao = _engine.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()


@pytest.fixture(autouse=True)
def _cache_limpo():
    limpar_todos()
    yield
    limpar_todos()


@pytest.fixture
def blob_ligado(monkeypatch):
    monkeypatch.setattr(
        blob,
        "obter_configuracao",
        lambda: Configuracao(_env_file=None, blob_url=AZURITE, blob_contenedor="evidencias-teste"),
    )


@pytest.fixture
def cliente(sessao):
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = configuracao_real
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def ficha(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    return apoio.registrar(cliente, csrf, a.id, triagem=PROFUNDA)


def _enviar(cliente, csrf, ativo_id, *, pergunta="i5", nome="backup.pdf", dados=PDF, tipo=None):
    return cliente.post(
        f"/api/ativos/{ativo_id}/evidencias",
        data={"pergunta_id": pergunta},
        files={"arquivo": (nome, dados, tipo or "application/pdf")},
        headers=csrf,
    )


def _pergunta(ficha, pid):
    return next(p for c in ficha["camadas"] for p in c["perguntas"] if p["id"] == pid)


@precisa_do_azurite
def test_envia_baixa_e_a_ficha_mostra(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _enviar(cliente, csrf, ficha["id"])
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["nome"] == "backup.pdf"
    assert ev["tamanho"] == len(PDF)
    assert ev["tipo_mime"] == "application/pdf"

    atual = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert [e["id"] for e in _pergunta(atual, "i5")["evidencias"]] == [ev["id"]]

    apoio.entra_com_papel(cliente, sessao, "leitura")
    baixado = cliente.get(f"/api/ativos/{ficha['id']}/evidencias/{ev['id']}")
    assert baixado.status_code == 200
    assert baixado.content == PDF
    assert baixado.headers["content-type"].startswith("application/pdf")
    assert baixado.headers["content-disposition"].startswith("attachment")
    assert baixado.headers["x-content-type-options"] == "nosniff"


@precisa_do_azurite
def test_o_nome_com_acento_e_aspas_nao_quebra_o_cabecalho(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    nome = 'relatório "final"\r\nX-Inj: 1.pdf'
    r = _enviar(cliente, csrf, ficha["id"], nome=nome)
    assert r.status_code == 201, r.text
    baixado = cliente.get(f"/api/ativos/{ficha['id']}/evidencias/{r.json()['id']}")
    assert baixado.status_code == 200
    assert "x-inj" not in baixado.headers


@precisa_do_azurite
def test_registra_o_fato_no_historico(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    _enviar(cliente, csrf, ficha["id"])
    eventos = list(
        sessao.scalars(
            select(AtivoEvento).where(
                AtivoEvento.ativo_id == ficha["id"], AtivoEvento.tipo == "evidencia"
            )
        )
    )
    assert len(eventos) == 1
    assert "backup.pdf" in eventos[0].texto


@precisa_do_azurite
def test_evidencia_de_outro_ativo_e_404(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ev = _enviar(cliente, csrf, ficha["id"]).json()
    a = apoio.area(sessao)
    outro = apoio.registrar(cliente, csrf, a.id)
    assert cliente.get(f"/api/ativos/{outro['id']}/evidencias/{ev['id']}").status_code == 404


def test_quem_so_le_nao_envia(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao, "leitura")
    assert _enviar(cliente, csrf, ficha["id"]).status_code == 403
    assert sessao.scalar(select(Evidencia).where(Evidencia.ativo_id == ficha["id"])) is None


def test_sem_sessao_nao_baixa(cliente, ficha):
    cliente.cookies.clear()
    r = cliente.get(f"/api/ativos/{ficha['id']}/evidencias/00000000-0000-4000-8000-000000000000")
    assert r.status_code == 401


def test_gestor_fora_da_torre_nao_envia(cliente, sessao, ficha, blob_ligado):
    t = apoio.torre(sessao)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "torre_id": t.id},
        headers=plataforma,
    )
    assert r.status_code == 200, r.text
    csrf = apoio.entra_com_papel(cliente, sessao, "gestor_torre", irrestrito=False)
    assert _enviar(cliente, csrf, ficha["id"]).status_code == 403


@pytest.mark.parametrize(
    "ajuste",
    [
        {"nome": "programa.exe", "tipo": "application/x-msdownload"},
        {"nome": "programa.pdf", "dados": b"MZ executavel"},
        {"nome": "relatorio.exe"},
        {"dados": b""},
    ],
)
def test_arquivo_recusado_na_porta_nao_grava_nada(cliente, sessao, ficha, blob_ligado, ajuste):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _enviar(cliente, csrf, ficha["id"], **ajuste).status_code == 422
    assert sessao.scalar(select(Evidencia).where(Evidencia.ativo_id == ficha["id"])) is None


def test_pergunta_inexistente_e_404(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _enviar(cliente, csrf, ficha["id"], pergunta="inventada").status_code == 404


def test_pergunta_de_outra_natureza_e_422(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _enviar(cliente, csrf, ficha["id"], pergunta="a3").status_code == 422


def test_sem_armazenamento_configurado_e_503_em_portugues(cliente, sessao, ficha, monkeypatch):
    monkeypatch.setattr(
        blob, "obter_configuracao", lambda: Configuracao(_env_file=None, blob_url="")
    )
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _enviar(cliente, csrf, ficha["id"])
    assert r.status_code == 503
    assert "armazenamento" in r.json()["detalhe"]


def test_a_aplicacao_nao_apaga_evidencia(sessao):
    """Sem rota de apagar e sem o direito: a evidência é prova."""
    pode = sessao.scalar(select(func.has_table_privilege("painel_app", "evidencia", "DELETE")))
    assert pode is False
