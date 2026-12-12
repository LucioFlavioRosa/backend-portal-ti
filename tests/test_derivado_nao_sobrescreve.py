"""§6.1: o derivado é gravado, marcado e nunca passa por cima do que a pessoa disse."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import Resposta
from app.configuracao import obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

_engine = create_engine(URL, pool_pre_ping=True)
SEM_DADOS_PESSOAIS = ["sim", "nao", "sim", "sim"]
SAAS = "Responsabilidade do fornecedor (SaaS)"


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
def cliente(sessao):
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = configuracao_real
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _pergunta(ficha, pid):
    return next(p for c in ficha["camadas"] for p in c["perguntas"] if p["id"] == pid)


def _hospedagem(cliente, csrf, ficha, *hospedagens):
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/hospedagem",
        json={
            "versao": ficha["versao"],
            "hospedagens": list(hospedagens),
            "hospedagem_confirmada": True,
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def csrf(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


@pytest.fixture
def area(sessao):
    return apoio.area(sessao)


def test_registro_grava_os_derivados_marcados(cliente, csrf, area):
    ficha = apoio.registrar(
        cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS, modelo_gestao="fornecedor"
    )
    s1 = _pergunta(ficha, "s1")
    assert (s1["resposta"], s1["origem"], s1["derivada_de"]) == ("Não", "derivada", "registro")
    o2 = _pergunta(ficha, "o2")
    assert (o2["resposta"], o2["derivada_de"]) == ("Fornecedor do produto", "registro")
    assert "Preenchida a partir" in s1["dica"]


def test_derivado_conta_como_respondido(cliente, csrf, area):
    ficha = apoio.registrar(cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS)
    assert "s1" not in {p["chave"] for p in ficha["pendencias"]}


def test_saas_preenche_e_trocar_a_hospedagem_apaga_os_intactos(cliente, csrf, area):
    ficha = apoio.registrar(
        cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS, modelo_gestao="fornecedor"
    )
    # O registro com fornecedor gerido por ele já propõe SaaS.
    assert _pergunta(ficha, "i11")["resposta"] == SAAS
    assert _pergunta(ficha, "i11")["derivada_de"] == "onde_roda"

    nova = _hospedagem(cliente, csrf, ficha, "azure")
    assert _pergunta(nova, "i11")["resposta"] is None
    assert _pergunta(nova, "i4")["resposta"] is None
    assert _pergunta(nova, "i5")["resposta"] is None


def test_voltar_para_saas_preenche_de_novo(cliente, csrf, area):
    ficha = apoio.registrar(
        cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS, modelo_gestao="fornecedor"
    )
    fora = _hospedagem(cliente, csrf, ficha, "azure")
    de_volta = _hospedagem(cliente, csrf, fora, "saas")
    assert _pergunta(de_volta, "i11")["resposta"] == SAAS


def test_pessoa_altera_e_o_derivado_nao_volta(cliente, csrf, area):
    ficha = apoio.registrar(
        cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS, modelo_gestao="fornecedor"
    )
    p = _pergunta(ficha, "i11")
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/i11",
        json={"valor": "Até 1 h", "versao": p["versao"]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    alterada = _pergunta(r.json(), "i11")
    assert (alterada["resposta"], alterada["origem"], alterada["derivada_de"]) == (
        "Até 1 h",
        "declarada",
        None,
    )

    fora = _hospedagem(cliente, csrf, r.json(), "azure")
    assert _pergunta(fora, "i11")["resposta"] == "Até 1 h"
    de_volta = _hospedagem(cliente, csrf, fora, "saas")
    assert _pergunta(de_volta, "i11")["resposta"] == "Até 1 h"
    assert _pergunta(de_volta, "i11")["origem"] == "declarada"


def test_confirmar_o_mesmo_valor_torna_declarada(cliente, csrf, area):
    ficha = apoio.registrar(cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS)
    p = _pergunta(ficha, "s1")
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/s1",
        json={"valor": "Não", "versao": p["versao"]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert _pergunta(r.json(), "s1")["origem"] == "declarada"


def test_salvar_outro_campo_da_camada_1_nao_mexe_na_resposta(cliente, csrf, area):
    ficha = apoio.registrar(cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS)
    p = _pergunta(ficha, "s1")
    cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/s1",
        json={"nao_sei": True, "versao": p["versao"]},
        headers=csrf,
    )
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "cmdb_codigo": "CI-1"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert _pergunta(r.json(), "s1")["nao_sei"] is True


def test_apagar_o_derivado_o_faz_voltar_ao_salvar_a_camada_1(cliente, csrf, area):
    """Resposta apagada é pergunta sem resposta: §6.1 reaplica ao salvar a Camada 1."""
    ficha = apoio.registrar(cliente, csrf, area.id, triagem=SEM_DADOS_PESSOAIS)
    p = _pergunta(ficha, "s1")
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/s1",
        json={"valor": "", "versao": p["versao"]},
        headers=csrf,
    )
    assert _pergunta(r.json(), "s1")["resposta"] is None
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "cmdb_codigo": "CI-1"},
        headers=csrf,
    )
    assert _pergunta(r.json(), "s1")["origem"] == "derivada"


def test_quem_nao_declarou_dado_pessoal_nao_ganha_derivado_de_s1(cliente, csrf, area):
    ficha = apoio.registrar(cliente, csrf, area.id, triagem=["sim", "nao_sei", "sim", "sim"])
    assert _pergunta(ficha, "s1")["resposta"] is None


def test_derivado_nao_entra_no_que_o_modulo_herda(cliente, csrf, sessao, area):
    """O vazio do módulo vale a resposta do pai: um derivado gravado nele a esconderia."""
    pai = apoio.registrar(cliente, csrf, area.id)
    ficha = apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=SEM_DADOS_PESSOAIS,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    i11 = _pergunta(ficha, "i11")
    assert i11["motivo_da_dispensa"] is None
    assert i11["herda_se_vazia"] is True
    assert i11["herdada_de_id"] == pai["id"]
    assert sessao.get(Resposta, (ficha["id"], "i11")) is None
