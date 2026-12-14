"""As pendências que o teste adversarial abriu (P79 a P87): o provisório de hoje, travado.

Cada teste leva o número da decisão. Quando o dono do produto decidir, muda a constante do
ponto único e este teste junto.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.casos_de_uso import administrar_acessos, ler_ficha, manter_organizacao
from app.configuracao import obter_configuracao
from app.dominio import busca_por_palavras, politica, respostas
from app.esquemas import ativos as esquemas_de_ativos
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

_engine = create_engine(URL, pool_pre_ping=True)

INTERMEDIARIA = ["nao", "sim", "sim", "nao"]


@pytest.fixture
def sessao():
    conexao = _engine.connect()
    transacao = conexao.begin()
    s = Session(bind=conexao, expire_on_commit=False)
    try:
        yield s
    finally:
        s.close()
        transacao.rollback()
        conexao.close()


@pytest.fixture
def cliente(sessao):
    limpar_todos()
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = configuracao_real
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        limpar_todos()


def _responder(cliente, csrf, ativo_id, pergunta, valor, versao=0, **extra):
    return cliente.put(
        f"/api/ativos/{ativo_id}/respostas/{pergunta}",
        json={"valor": valor, "nao_sei": False, "versao": versao, **extra},
        headers=csrf,
    )


def test_p79_ativo_descontinuado_continua_editavel(cliente, sessao):
    assert politica.DESCONTINUADO_SEGUE_EDITAVEL is True
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, triagem=INTERMEDIARIA)
    url = f"/api/ativos/{ficha['id']}"
    desativada = cliente.post(f"{url}/desativacao", json={"versao": ficha["versao"]}, headers=csrf)
    assert desativada.status_code == 200, desativada.text
    atual = desativada.json()

    assert atual["permissoes"]["editar_ficha"] is True
    descricao = cliente.patch(
        f"{url}/paisagem",
        json={"versao": atual["versao"], "descricao": "Outra descrição"},
        headers=csrf,
    )
    assert descricao.status_code == 200, descricao.text
    assert _responder(cliente, csrf, ficha["id"], "o3", "2027-03").status_code == 200


def test_p80_p106_comum_nao_registra(cliente, sessao):
    """P80 mudou com a P106: registra só quem tem a bandeira, o perfil Owner ou Superusuário."""
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")

    assert cliente.get("/api/eu").json()["bandeiras"]["registra_ativo"] is False
    recusa = cliente.post("/api/ativos", json=apoio.corpo_do_registro(), headers=csrf)
    assert recusa.status_code == 403


def test_p81_quem_le_ve_o_email_das_pessoas(cliente, sessao):
    assert manter_organizacao.QUEM_LE_VE_EMAIL_DAS_PESSOAS is True
    nome = f"Pessoa Visivel {apoio.sufixo()}"
    apoio.pessoa(sessao, nome=nome, email=f"{apoio.sufixo()}@exemplo.invalid")
    apoio.entra_com_papel(cliente, sessao, "comum")

    achadas = cliente.get("/api/pessoas", params={"q": nome}).json()

    assert achadas and achadas[0]["email"]


def test_p82_campo_desconhecido_registro_e_resposta_ignoram_paisagem_recusa(cliente, sessao):
    assert esquemas_de_ativos.CAMPO_DESCONHECIDO_NO_REGISTRO_E_NA_RESPOSTA == "ignore"
    csrf = apoio.entra_com_papel(cliente, sessao)

    registro = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(campo_inventado="x"), headers=csrf
    )
    assert registro.status_code == 201, registro.text
    ficha = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(triagem=INTERMEDIARIA),
        headers=csrf,
    ).json()
    resposta = _responder(cliente, csrf, ficha["id"], "o3", "2027-03", campo_inventado="x")
    assert resposta.status_code == 200, resposta.text
    paisagem = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": resposta.json()["versao"], "campo_inventado": "x"},
        headers=csrf,
    )
    assert paisagem.status_code == 422


@pytest.mark.parametrize("expira_em", ["2000-01-01", "9999-12-31"])
def test_p83_prazo_do_acesso_sem_limite(cliente, sessao, expira_em):
    assert administrar_acessos.PRAZO_DO_ACESSO_SEM_LIMITE is True
    admin = apoio.usuario_com_papel(sessao, "superusuario")
    alvo = apoio.usuario_com_papel(sessao, None)
    csrf = apoio.entra(cliente, admin)

    resposta = cliente.put(
        f"/api/acessos/{alvo.id}",
        json={
            "papel": "comum",
            "acesso_irrestrito": True,
            "expira_em": expira_em,
            "versao_vista": None,
        },
        headers=csrf,
    )

    assert resposta.status_code < 300, resposta.text


def test_p83_conta_desativada_recebe_concessao(cliente, sessao):
    assert administrar_acessos.CONTA_DESATIVADA_RECEBE_CONCESSAO is True
    admin = apoio.usuario_com_papel(sessao, "superusuario")
    alvo = apoio.usuario_com_papel(sessao, None)
    alvo.ativo = False
    sessao.flush()
    csrf = apoio.entra(cliente, admin)

    resposta = cliente.put(
        f"/api/acessos/{alvo.id}",
        json={"papel": "comum", "acesso_irrestrito": True, "versao_vista": None},
        headers=csrf,
    )

    assert resposta.status_code < 300, resposta.text


def test_p84_mes_do_ano_zero_e_aceito(cliente, sessao):
    assert respostas.ANO_MINIMO_DO_MES == 0
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, triagem=INTERMEDIARIA)

    assert _responder(cliente, csrf, ficha["id"], "o3", "0000-01").status_code == 200


def test_p85_busca_do_inventario_depende_da_ordem_e_a_de_pessoas_nao(cliente, sessao):
    assert busca_por_palavras.BUSCA_DO_INVENTARIO_EM_QUALQUER_ORDEM is False
    csrf = apoio.entra_com_papel(cliente, sessao)
    marca = apoio.sufixo()
    apoio.registrar(cliente, csrf, nome=f"Alfa{marca} Beta{marca}")
    apoio.pessoa(sessao, nome=f"Gama{marca} Delta{marca}", email=f"{marca}@exemplo.invalid")

    def achou(url, q):
        corpo = cliente.get(url, params={"q": q}).json()
        lista = corpo["resultados"] if isinstance(corpo, dict) else corpo
        return len(lista) > 0

    assert achou("/api/busca", f"alfa{marca} beta{marca}")
    assert not achou("/api/busca", f"beta{marca} alfa{marca}")
    assert achou("/api/ativos", f"alfa{marca} beta{marca}")
    assert not achou("/api/ativos", f"beta{marca} alfa{marca}")
    assert achou("/api/pessoas", f"delta{marca} gama{marca}")


def test_p86_f60_a_justificativa_da_reclassificacao_vai_para_o_historico(cliente, sessao):
    # REGRAS §10: a justificativa é opcional; escrita, vai para o histórico.
    assert ler_ficha.JUSTIFICATIVA_NO_HISTORICO is True
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, triagem=["nao_sei"] * 4)
    justificativa = f"Motivo {apoio.sufixo()}"

    feita = cliente.post(
        f"/api/ativos/{ficha['id']}/reclassificacoes",
        json={
            "respostas_do_registro": {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"},
            "modelo_gestao": "ti",
            "produto": {"produto": "nao"},
            "triagem": ["sim", "sim", "sim", "nao_sei"],
            "justificativa": justificativa,
        },
        headers=csrf,
    )
    assert feita.status_code == 201, feita.text

    historico = cliente.get(f"/api/ativos/{ficha['id']}/historico").json()
    reclassificacao = [i for i in historico if i["tipo"] == "reclassificacao_feita"]
    assert reclassificacao
    assert reclassificacao[0]["texto"].endswith(f"Justificativa: {justificativa}")


def test_p87_nao_sei_e_nada_para_junto_dividem_a_resposta_da_d3(cliente, sessao):
    assert respostas.NAO_SEI_NAS_DEPENDENCIAS is True
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, triagem=INTERMEDIARIA)
    marcada = cliente.put(
        f"/api/ativos/{ficha['id']}/dependencias",
        json={"versao": ficha["versao"], "sem_impacto": True},
        headers=csrf,
    )
    assert marcada.status_code == 200, marcada.text

    nao_sei = cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/d3",
        json={"valor": None, "nao_sei": True, "versao": 1},
        headers=csrf,
    )

    assert nao_sei.status_code == 200, nao_sei.text
