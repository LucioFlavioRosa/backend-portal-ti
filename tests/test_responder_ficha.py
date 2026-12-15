"""Responder a ficha, uma pergunta por vez: versão, dispensa, opções, trilha e permissões."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import AtivoAuditoria
from app.configuracao import obter_configuracao
from app.dominio.erros import RegraViolada
from app.dominio.perguntas import SUPORTE_INTERNO, PerguntaResolvida
from app.dominio.respostas import NAO_SEI, valor_da_resposta
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

_engine = create_engine(URL, pool_pre_ping=True)
PROFUNDA = ["sim", "sim", "sim", "nao"]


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


@pytest.fixture
def ficha(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    return apoio.registrar(cliente, csrf, a.id, triagem=PROFUNDA)


def _responder(cliente, csrf, ativo_id, pergunta, **corpo):
    corpo.setdefault("versao", 0)
    return cliente.put(f"/api/ativos/{ativo_id}/respostas/{pergunta}", json=corpo, headers=csrf)


def _pergunta(ficha, pid):
    return next(p for c in ficha["camadas"] for p in c["perguntas"] if p["id"] == pid)


def _resolvida(**ajustes) -> PerguntaResolvida:
    base = {
        "id": "x",
        "camada": 3,
        "secao": "donos",
        "texto": "?",
        "nivel": "intermediaria",
        "tipo_resposta": "texto",
        "tipo_dependencia": None,
        "opcoes": None,
        "dica": None,
        "exemplo": None,
        "motivo_da_dispensa": None,
    }
    return PerguntaResolvida(**{**base, **ajustes})


# -- a regra, sem banco ---------------------------------------------------------


def test_nao_sei_vira_o_valor_nao_sei_e_conta_como_resposta():
    assert valor_da_resposta(_resolvida(), None, nao_sei=True) == NAO_SEI


def test_texto_vazio_e_apagar():
    assert valor_da_resposta(_resolvida(), "   ", nao_sei=False) is None
    assert valor_da_resposta(_resolvida(), None, nao_sei=False) is None


def test_texto_vai_sem_espaco_nas_pontas():
    assert valor_da_resposta(_resolvida(), "  ACME  ", nao_sei=False) == "ACME"


def test_texto_longo_demais_e_recusado():
    with pytest.raises(RegraViolada, match="longa"):
        valor_da_resposta(_resolvida(), "x" * 4001, nao_sei=False)


def test_opcao_fora_da_lista_e_recusada():
    p = _resolvida(tipo_resposta="opcoes", opcoes=("A", "B"))
    assert valor_da_resposta(p, "A", nao_sei=False) == "A"
    with pytest.raises(RegraViolada, match="opções"):
        valor_da_resposta(p, "C", nao_sei=False)


@pytest.mark.parametrize("valor", ["2026-13", "2026", "26-01", "janeiro", "2026-00"])
def test_mes_invalido_e_recusado(valor):
    with pytest.raises(RegraViolada, match="mês"):
        valor_da_resposta(_resolvida(tipo_resposta="mes"), valor, nao_sei=False)


def test_mes_valido():
    assert valor_da_resposta(_resolvida(tipo_resposta="mes"), "2027-03", nao_sei=False) == "2027-03"


def test_dispensada_e_recusada_com_o_motivo():
    p = _resolvida(motivo_da_dispensa="módulo: herda da plataforma-pai")
    with pytest.raises(RegraViolada, match="herda da plataforma-pai"):
        valor_da_resposta(p, "x", nao_sei=False)


def test_dependencia_nao_se_responde_por_aqui():
    p = _resolvida(tipo_resposta="dependencias")
    with pytest.raises(RegraViolada, match="dependências"):
        valor_da_resposta(p, "x", nao_sei=False)


# -- a rota ---------------------------------------------------------------------


def test_responder_grava_com_origem_declarada_e_atualiza_a_ficha(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = ficha["completude"]
    # o2 é obrigatória do registro: responder sobe a completude e tira a pendência.
    r = _responder(cliente, csrf, ficha["id"], "o2", valor=SUPORTE_INTERNO)
    assert r.status_code == 200, r.text
    nova = r.json()
    p = _pergunta(nova, "o2")
    assert p["resposta"] == SUPORTE_INTERNO
    assert p["origem"] == "declarada"
    assert p["versao"] == 1
    assert p["nao_sei"] is False
    assert nova["completude"] > antes
    assert "o2" not in {x["chave"] for x in nova["pendencias"]}


def test_nao_sei_fica_a_confirmar_nas_pendencias(cliente, sessao, ficha):
    """Refinamento de campos, §6.3: "Não sei" deixa de contar como respondida."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    nova = _responder(cliente, csrf, ficha["id"], "o2", nao_sei=True).json()
    p = _pergunta(nova, "o2")
    assert p["nao_sei"] is True
    assert p["resposta"] == NAO_SEI
    pendencias = {x["chave"]: x["texto"] for x in nova["pendencias"]}
    # FN-1 (CA-308): a pendência do "Não sei" diz "Não sei:".
    assert pendencias["o2"].startswith("Não sei: ")


def test_a_resposta_nao_mexe_na_versao_do_ativo(cliente, sessao, ficha):
    """Quem preenche a Camada 1 não pode tomar 409 porque outro respondeu uma pergunta."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    nova = _responder(cliente, csrf, ficha["id"], "o4", valor="ACME").json()
    assert nova["versao"] == ficha["versao"]


def test_versao_desatualizada_e_409_e_nao_grava(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="um").status_code == 200
    r = _responder(cliente, csrf, ficha["id"], "o4", valor="dois", versao=0)
    assert r.status_code == 409
    assert "Recarregue" in r.json()["detalhe"]
    atual = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert _pergunta(atual, "o4")["resposta"] == "um"


def test_respostas_diferentes_nao_conflitam(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="um").status_code == 200
    r = _responder(cliente, csrf, ficha["id"], "s1", valor="Sim, dado pessoal")
    assert r.status_code == 200


def test_apagar_tira_a_resposta_e_volta_a_pendencia(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    _responder(cliente, csrf, ficha["id"], "o2", valor=SUPORTE_INTERNO)
    nova = _responder(cliente, csrf, ficha["id"], "o2", valor="", versao=1).json()
    p = _pergunta(nova, "o2")
    assert p["resposta"] is None
    assert p["origem"] is None
    assert p["versao"] == 2
    assert "o2" in {x["chave"] for x in nova["pendencias"]}


def test_apagar_e_recriar_nao_deixa_a_gravacao_antiga_passar(cliente, sessao, ficha):
    """A versão nunca volta: senão, quem ficou com a tela velha sobrescreve sem ver."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    _responder(cliente, csrf, ficha["id"], "o4", valor="um")
    _responder(cliente, csrf, ficha["id"], "o4", valor="", versao=1)
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="dois", versao=2).status_code == 200
    r = _responder(cliente, csrf, ficha["id"], "o4", valor="velha", versao=1)
    assert r.status_code == 409


def test_a_aplicacao_nao_apaga_resposta(sessao):
    pode = sessao.scalar(select(func.has_table_privilege("painel_app", "resposta", "DELETE")))
    assert pode is False


def test_apagar_o_que_nao_existe_nao_quebra(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="").status_code == 200


def test_pergunta_inexistente_e_404(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _responder(cliente, csrf, ficha["id"], "inventada", valor="x").status_code == 404


def test_pergunta_de_outra_natureza_e_422(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _responder(cliente, csrf, ficha["id"], "a3", valor="UiPath")
    assert r.status_code == 422, r.text
    assert "natureza" in r.json()["detalhe"]


def test_a_opcao_tirada_pelo_reaproveitamento_tambem_e_recusada(cliente, sessao):
    """§6.2: quem disse no registro que guarda dados pessoais não pode responder "Não" em s1."""
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, a.id, triagem=PROFUNDA)
    r = _responder(cliente, csrf, ficha["id"], "s1", valor="Não")
    assert r.status_code == 422, r.text


def test_ativo_inexistente_e_404(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _responder(cliente, csrf, "00000000-0000-4000-8000-000000000000", "o4", valor="x")
    assert r.status_code == 404


def test_ferramenta_da_automacao_alimenta_a_camada_1(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(
        cliente,
        csrf,
        a.id,
        triagem=PROFUNDA,
        modelo_gestao="ti",
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "a", "quem": "ti"},
    )
    assert ficha["classificacao"]["natureza"] == "automacao"
    campos = {c["chave"]: c["situacao"] for c in ficha["camada_1"]}
    assert campos["ferramenta_da_automacao"] == "opcional"
    nova = _responder(cliente, csrf, ficha["id"], "a3", valor="UiPath").json()
    campos = {c["chave"]: c["situacao"] for c in nova["camada_1"]}
    assert campos["ferramenta_da_automacao"] == "ok"
    assert nova["paisagem"]["ferramenta_da_automacao"] == "UiPath"
    assert nova["paisagem"]["ferramenta_da_automacao_versao"] == 1
    assert "UiPath" in nova["paisagem"]["opcoes_da_ferramenta"]
    recusada = _responder(cliente, csrf, ficha["id"], "a3", valor="Inventada", versao=1)
    assert recusada.status_code == 422, recusada.text
    itens = cliente.get(f"/api/ativos/{ficha['id']}/historico").json()
    assert any(i["texto"] == "Respondeu: Ferramenta da automação" for i in itens)


# -- permissões -----------------------------------------------------------------


def test_quem_so_le_nao_responde(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="x").status_code == 403


def test_sem_sessao_e_401(cliente, ficha):
    cliente.cookies.clear()
    r = cliente.put(f"/api/ativos/{ficha['id']}/respostas/o4", json={"valor": "x", "versao": 0})
    assert r.status_code == 401


def test_sem_csrf_e_recusado(cliente, sessao, ficha):
    apoio.entra_com_papel(cliente, sessao)
    r = cliente.put(f"/api/ativos/{ficha['id']}/respostas/o4", json={"valor": "x", "versao": 0})
    assert r.status_code == 403


def test_gestor_fora_da_torre_nao_responde(cliente, sessao, ficha):
    t = apoio.torre(sessao)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "torre_id": t.id},
        headers=plataforma,
    )
    assert r.status_code == 200, r.text
    csrf = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="x").status_code == 403


def test_owner_responde_a_propria(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    p = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "owner_id": str(p.id)},
        headers=plataforma,
    )
    assert r.status_code == 200, r.text
    csrf = apoio.entra(cliente, u)
    assert _responder(cliente, csrf, ficha["id"], "o4", valor="x").status_code == 200


# -- trilha e histórico -----------------------------------------------------------


def _trilha(sessao, ativo_id):
    return list(
        sessao.scalars(
            select(AtivoAuditoria)
            .where(AtivoAuditoria.ativo_id == ativo_id, AtivoAuditoria.tabela == "resposta")
            .order_by(AtivoAuditoria.id)
        )
    )


def test_a_trilha_diz_a_pergunta_quem_e_o_valor(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "superusuario")
    csrf = apoio.entra(cliente, u)
    _responder(cliente, csrf, ficha["id"], "o4", valor="um")
    _responder(cliente, csrf, ficha["id"], "o4", valor="dois", versao=1)
    linhas = [x for x in _trilha(sessao, ficha["id"]) if x.campo == "o4:valor"]
    assert [(x.valor_anterior, x.valor_novo) for x in linhas] == [(None, "um"), ("um", "dois")]
    assert {x.usuario_id for x in linhas} == {u.id}


def test_a_trilha_nao_registra_data_nem_versao(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    _responder(cliente, csrf, ficha["id"], "o4", valor="um")
    _responder(cliente, csrf, ficha["id"], "o4", valor="dois", versao=1)
    campos = {x.campo for x in _trilha(sessao, ficha["id"]) if x.campo.startswith("o4:")}
    assert campos <= {"o4:valor", "o4:nao_sei", "o4:origem"}


def test_o_historico_mostra_a_pergunta_em_palavras(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    _responder(cliente, csrf, ficha["id"], "o4", valor="um")
    itens = cliente.get(f"/api/ativos/{ficha['id']}/historico").json()
    achados = [i for i in itens if i["tipo"] == "resposta" and i["campo"] == "o4"]
    assert len(achados) == 1
    assert achados[0]["texto"].startswith("Respondeu: ")
    assert achados[0]["valor_novo"] == "um"
    assert "o4:" not in achados[0]["texto"]
