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

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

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

    apoio.entra_com_papel(cliente, sessao, "comum")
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
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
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
    csrf = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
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


@pytest.mark.papeis_do_banco
def test_os_direitos_de_evidencia_sao_os_do_modelo(sessao):
    """MODELO §9. A API ainda não tem rota de apagar; o direito já vem como o modelo pede."""
    for direito in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        pode = sessao.scalar(select(func.has_table_privilege("painel_app", "evidencia", direito)))
        assert pode is True, direito


@precisa_do_azurite
def test_arquivo_maior_que_o_teto_das_outras_rotas_passa(cliente, sessao, ficha, blob_ligado):
    """O teto de 1 MiB vale para o resto da API; aqui o limite é o da evidência."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    grande = PDF + b"x" * (3 * 1024 * 1024)
    r = _enviar(cliente, csrf, ficha["id"], dados=grande)
    assert r.status_code == 201, r.text
    assert r.json()["tamanho"] == len(grande)
    baixado = cliente.get(f"/api/ativos/{ficha['id']}/evidencias/{r.json()['id']}")
    assert baixado.content == grande


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_planilha_acima_de_25_mb_e_recusada(cliente, sessao, ficha, blob_ligado):
    csrf = apoio.entra_com_papel(cliente, sessao)
    dados = b"PK\x03\x04" + b"x" * (25 * 1024 * 1024)
    r = _enviar(cliente, csrf, ficha["id"], nome="dados.xlsx", dados=dados, tipo=XLSX)
    assert r.status_code == 422, r.text
    assert "25 MB" in r.json()["detalhe"]


@precisa_do_azurite
def test_pdf_acima_de_25_mb_passa(cliente, sessao, ficha, blob_ligado):
    """Só a planilha fica em 25 MB. Os outros vão até o limite geral, no Blob."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _enviar(cliente, csrf, ficha["id"], dados=PDF + b"x" * (26 * 1024 * 1024))
    assert r.status_code == 201, r.text


def test_acima_do_limite_geral_e_recusado(cliente, sessao, ficha, monkeypatch):
    monkeypatch.setattr(
        blob,
        "obter_configuracao",
        lambda: Configuracao(_env_file=None, blob_url=AZURITE or "x", blob_tamanho_maximo=1024),
    )
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _enviar(cliente, csrf, ficha["id"], dados=PDF + b"x" * 2048)
    assert r.status_code == 422, r.text


def test_outras_rotas_seguem_com_o_teto_de_um_mega(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/o4",
        json={"valor": "x" * (2 * 1024 * 1024), "versao": 0},
        headers=csrf,
    )
    assert r.status_code == 413


def test_quem_nao_pode_recebe_403_mesmo_sem_armazenamento(cliente, sessao, ficha, monkeypatch):
    """A permissão vem primeiro: quem não pode não fica sabendo como o ambiente está."""
    monkeypatch.setattr(
        blob, "obter_configuracao", lambda: Configuracao(_env_file=None, blob_url="")
    )
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _enviar(cliente, csrf, ficha["id"]).status_code == 403


def test_o_limite_vem_da_configuracao_e_a_ficha_o_informa(cliente, sessao, ficha, monkeypatch):
    monkeypatch.setattr(
        blob,
        "obter_configuracao",
        lambda: Configuracao(
            _env_file=None,
            blob_url=AZURITE or "x",
            blob_tamanho_maximo=1000,
            blob_tamanho_maximo_da_planilha=100,
        ),
    )
    csrf = apoio.entra_com_papel(cliente, sessao)
    atual = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    assert atual["tamanho_maximo_da_evidencia"] == 1000
    assert atual["tamanho_maximo_da_planilha"] == 100


def test_por_padrao_500_mb_e_25_mb_na_planilha():
    c = Configuracao(_env_file=None)
    assert c.blob_tamanho_maximo == 500 * 1024 * 1024
    assert c.blob_tamanho_maximo_da_planilha == 25 * 1024 * 1024


def test_arquivo_acima_de_um_limite_menor_e_recusado(cliente, sessao, ficha, monkeypatch):
    monkeypatch.setattr(
        blob,
        "obter_configuracao",
        lambda: Configuracao(_env_file=None, blob_url=AZURITE or "x", blob_tamanho_maximo=10),
    )
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _enviar(cliente, csrf, ficha["id"]).status_code == 422


def test_a_conexao_do_banco_nao_fica_presa_durante_o_envio(cliente, sessao, ficha, monkeypatch):
    """Um arquivo grande leva minutos até o Blob: com transação aberta, o pool se esgota."""
    transacoes = []

    def guardar(_caminho, _dados, _tipo):
        transacoes.append(sessao.in_transaction())

    monkeypatch.setattr(blob, "guardar", guardar)
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _enviar(cliente, csrf, ficha["id"]).status_code == 201
    assert transacoes == [False]


def test_o_arquivo_vai_ao_blob_em_partes_e_nao_em_bytes(cliente, sessao, ficha, monkeypatch):
    recebidos = []
    monkeypatch.setattr(blob, "guardar", lambda _c, dados, _t: recebidos.append(dados))
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _enviar(cliente, csrf, ficha["id"]).status_code == 201
    assert not isinstance(recebidos[0], bytes)
    assert hasattr(recebidos[0], "read")


def test_corpo_acima_do_limite_e_barrado_antes_de_ser_lido(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        f"/api/ativos/{ficha['id']}/evidencias",
        content=b"x",
        headers={
            **csrf,
            "Content-Length": str(1024 * 1024 * 1024),
            "Content-Type": "multipart/form-data",
        },
    )
    assert r.status_code == 413
