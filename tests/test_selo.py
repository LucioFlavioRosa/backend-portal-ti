"""§12: o selo. Regra sem banco e, depois, pela API: F5, F6, E9, I6 e a reabertura."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel
from app.banco.tabelas_ativos import (
    Ativo,
    ExcecaoDeTecnologia,
    SeloAprovacao,
    SeloQuebra,
    Tecnologia,
    Triagem,
)
from app.banco.tabelas_organizacao import Pessoa
from app.configuracao import obter_configuracao
from app.dominio.selo import FatoDatado, Quebra, avaliar, bloqueio
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

APROVADO_EM = datetime(2026, 1, 10, 12, tzinfo=UTC)
HOJE = date(2026, 3, 1)


def _avaliar(**k):
    return avaliar(APROVADO_EM, 12, HOJE, **k)


def test_sem_aprovacao_e_nunca():
    assert avaliar(None, 12, HOJE).estado == "nunca"
    assert avaliar(None, 12, HOJE, titulos_das_divergencias=["x"]).estado == "nunca"


def test_aprovado_diz_quando_vence():
    r = _avaliar()
    assert r.estado == "aprovado"
    assert r.vence_em == date(2027, 1, 10)
    assert r.dias_para_vencer == 315


def test_quebra_depois_da_aprovacao_derruba_e_a_anterior_nao():
    depois = APROVADO_EM + timedelta(seconds=1)
    antes = APROVADO_EM - timedelta(days=1)
    r = _avaliar(quebras=[Quebra("Antiga", antes), Quebra("Criticidade alterada", depois)])
    assert r.estado == "verificar"
    assert r.motivos == ("Criticidade alterada",)


def test_divergencia_aberta_derruba():
    r = _avaliar(titulos_das_divergencias=["A", "B"])
    assert r.motivos == ("Divergência entre fontes em aberto: A; B",)


@pytest.mark.parametrize(
    "hoje,meses,estado",
    [
        (date(2027, 1, 10), 12, "aprovado"),
        (date(2027, 1, 11), 12, "verificar"),
        (date(2026, 7, 10), 6, "aprovado"),
        (date(2026, 7, 11), 6, "verificar"),
    ],
)
def test_prazo_sem_tolerancia(hoje, meses, estado):
    assert avaliar(APROVADO_EM, meses, hoje).estado == estado


def test_excecao_que_venceu_depois_da_aprovacao_derruba():
    r = _avaliar(excecoes_vencidas=[FatoDatado("Banco 1", date(2026, 2, 1))])
    assert r.motivos == ("Exceção de Banco 1 venceu em 01/02/2026",)


def test_excecao_que_venceu_antes_da_aprovacao_nao_derruba():
    r = _avaliar(excecoes_vencidas=[FatoDatado("Banco 1", date(2026, 1, 1))])
    assert r.estado == "aprovado"


def test_tecnologia_que_ficou_sem_suporte_depois_da_aprovacao_derruba():
    r = _avaliar(sem_suporte=[FatoDatado("Banco 1", date(2026, 2, 1))])
    assert r.motivos == ("Banco 1 ficou sem suporte do fabricante em 01/02/2026",)


def test_tecnologia_ja_sem_suporte_ao_aprovar_nao_derruba():
    assert _avaliar(sem_suporte=[FatoDatado("Banco 1", date(2025, 1, 1))]).estado == "aprovado"


@pytest.mark.parametrize(
    "ajuste,frase",
    [
        ({"situacao": "desativado"}, "Bloqueado: sistema descontinuado"),
        ({"na_fila": True}, "Bloqueado: ativo na fila de classificação"),
        ({"divergencias_abertas": 1}, "Bloqueado: divergências abertas"),
    ],
)
def test_bloqueios(ajuste, frase):
    base = {
        "situacao": "em-uso",
        "na_fila": False,
        "divergencias_abertas": 0,
    }
    assert frase in bloqueio(**{**base, **ajuste})
    assert bloqueio(**base) is None


# -- pela API ----------------------------------------------------------------------

_engine = create_engine(URL, pool_pre_ping=True)
PASSADO = (datetime.now(UTC).date() - timedelta(days=400)).isoformat()
LONGE = (datetime.now(UTC).date() + timedelta(days=2000)).isoformat()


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
def csrf(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


@pytest.fixture
def area(sessao):
    return apoio.area(sessao)


def _ficha(cliente, a):
    return cliente.get(f"/api/ativos/{a['id']}").json()


def _sem_divergencia(cliente, csrf, area):
    """Triagem só com "não sei": nada a contradizer."""
    return apoio.registrar(
        cliente, csrf, area.id, triagem=["nao_sei", "nao_sei", "nao_sei", "nao_sei"]
    )


def _aprovar(cliente, csrf, a):
    # O selo só aprova a ficha sem pendências (refinamento de campos, §6.4).
    apoio.deixar_aprovavel(cliente, a["id"])
    return cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf)


def _paisagem(cliente, csrf, a, **campos):
    f = _ficha(cliente, a)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem", json={"versao": f["versao"], **campos}, headers=csrf
    )
    assert r.status_code == 200, r.text
    return r.json()


def _resolver(cliente, csrf, a, d, justificativa="Conferido com a área responsável"):
    return cliente.post(
        f"/api/ativos/{a['id']}/divergencias/{d['id']}/resolucao",
        json={"assinatura": d["assinatura"], "justificativa": justificativa},
        headers=csrf,
    )


def test_ficha_nasce_sem_selo(cliente, csrf, area):
    selo = _ficha(cliente, _sem_divergencia(cliente, csrf, area))["selo"]
    assert selo["estado"] == "nunca"
    assert selo["pode_aprovar"] is True
    # Ficha nova tem pendências: o selo espera (refinamento de campos, §6.4).
    assert selo["bloqueio"].endswith("obrigatórias pendentes")
    assert selo["aprovador"]["papel"] == "Owner"


def test_aprovar_da_o_selo_e_grava_quem(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    r = _aprovar(cliente, csrf, a)
    assert r.status_code == 200, r.text
    selo = r.json()["selo"]
    assert selo["estado"] == "aprovado"
    assert selo["aprovado_por"]
    assert selo["vence_em"]
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).one()
    # Quem aprova é o superusuário, que não é o Owner do ativo: grava a contingência.
    assert z.papel_do_aprovador == "plataforma"
    textos = [i["texto"] for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()]
    assert any("Selo aprovado por" in t for t in textos)


def test_get_selo_e_o_mesmo_da_ficha(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    assert cliente.get(f"/api/ativos/{a['id']}/selo").json() == _ficha(cliente, a)["selo"]


def test_f6_editar_depois_de_aprovar_derruba_com_o_nome_do_campo(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    # Mudar um valor que existia derruba; preencher o vazio, não (§12.2, refinamento de campos).
    _paisagem(cliente, csrf, a, cmdb_codigo="CI-0")
    _aprovar(cliente, csrf, a)
    f = _paisagem(cliente, csrf, a, cmdb_codigo="CI-1")
    assert f["selo"]["estado"] == "verificar"
    assert f["selo"]["motivos"] == ["Código na CMDB alterado"]


def test_editar_sem_mudar_valor_nao_derruba(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    _paisagem(cliente, csrf, a, cmdb_codigo="CI-1")
    _aprovar(cliente, csrf, a)
    assert _paisagem(cliente, csrf, a, cmdb_codigo="CI-1")["selo"]["estado"] == "aprovado"


def test_editar_antes_de_aprovar_nao_grava_quebra(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    _paisagem(cliente, csrf, a, cmdb_codigo="CI-1")
    n = sessao.scalar(
        select(func.count()).select_from(SeloQuebra).where(SeloQuebra.ativo_id == a["id"])
    )
    assert n == 0


def test_aprovar_de_novo_zera_as_quebras(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    _aprovar(cliente, csrf, a)
    _paisagem(cliente, csrf, a, cmdb_codigo="CI-1")
    assert _aprovar(cliente, csrf, a).json()["selo"]["estado"] == "aprovado"


@pytest.mark.parametrize(
    "rota,corpo,motivo",
    [
        # O apoio deixa a ficha no Azure e com uma função: mudar o que existe derruba.
        ("hospedagem", {"hospedagens": ["onprem"], "hospedagem_confirmada": True}, "Onde roda"),
        (
            "funcoes",
            {"funcoes": ["P002"], "funcoes_confirmadas": True},
            "Funções de negócio alteradas",
        ),
    ],
)
def test_outras_rotas_da_camada_1_derrubam(cliente, csrf, area, rota, corpo, motivo):
    a = _sem_divergencia(cliente, csrf, area)
    funcao = cliente.get("/api/funcoes").json()[0]["id"]
    cliente.put(
        f"/api/ativos/{a['id']}/funcoes",
        json={
            "versao": _ficha(cliente, a)["versao"],
            "funcoes": [funcao],
            "funcoes_confirmadas": True,
        },
        headers=csrf,
    )
    _aprovar(cliente, csrf, a)
    f = _ficha(cliente, a)
    r = cliente.put(
        f"/api/ativos/{a['id']}/{rota}", json={"versao": f["versao"], **corpo}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert r.json()["selo"]["estado"] == "verificar"
    assert motivo in r.json()["selo"]["motivos"][0]


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_responder_derruba_com_a_pergunta(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    # Responder o vazio não derruba (§12.2): a resposta muda depois de aprovar.
    cliente.put(
        f"/api/ativos/{a['id']}/respostas/o1",
        json={"valor": "Não", "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    _aprovar(cliente, csrf, a)
    r = cliente.put(
        f"/api/ativos/{a['id']}/respostas/o1",
        json={"valor": "Sim", "nao_sei": False, "versao": 1},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["selo"]["estado"] == "verificar"
    assert "Resposta alterada" in r.json()["selo"]["motivos"][0]


def _tecnologia(cliente, csrf, padrao=LONGE):
    r = cliente.post(
        "/api/tecnologias",
        json={
            "tipo": "banco",
            "produto": f"Banco {apoio.sufixo()}",
            "versao": "1",
            "fim_suporte_padrao": padrao,
            "fonte_da_data": "site",
        },
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _ligar(cliente, csrf, a, *tecs):
    f = _ficha(cliente, a)
    r = cliente.put(
        f"/api/ativos/{a['id']}/tecnologias",
        json={"versao": f["versao"], "tecnologias": [t["id"] for t in tecs]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_ligar_tecnologia_derruba(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _aprovar(cliente, csrf, a)
    assert _ligar(cliente, csrf, a, t)["selo"]["motivos"] == ["Tecnologias de base alteradas"]


def test_salvar_dependencias_derruba(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    b = _sem_divergencia(cliente, csrf, area)
    _aprovar(cliente, csrf, a)
    f = _ficha(cliente, a)
    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": f["versao"],
            "ligacoes": [{"tipo": "infra", "origem_id": a["id"], "destino_id": b["id"]}],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["selo"]["motivos"] == ["Dependências alteradas"]


def test_e9_mudar_a_data_derruba_e_conta_os_selos(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    b = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    _ligar(cliente, csrf, b, t)
    _aprovar(cliente, csrf, a)
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fim_suporte_padrao": PASSADO},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    # `b` nunca foi aprovado: não muda de estado.
    assert r.json()["selos_que_mudam"] == 1
    selo = _ficha(cliente, a)["selo"]
    assert selo["estado"] == "verificar"
    assert "Data de fim de suporte de" in selo["motivos"][0]
    assert _ficha(cliente, b)["selo"]["estado"] == "nunca"


def test_mudar_so_a_fonte_nao_derruba(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    _aprovar(cliente, csrf, a)
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fonte_da_data": "contrato"},
        headers=csrf,
    )
    assert r.json()["selos_que_mudam"] == 0
    assert _ficha(cliente, a)["selo"]["estado"] == "aprovado"


def test_excecao_vencida_depois_da_aprovacao_derruba(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    f = cliente.post(
        f"/api/ativos/{a['id']}/excecoes",
        json={
            "tecnologia_id": t["id"],
            "valida_ate": LONGE,
            "justificativa": "Migração planejada para 2027",
        },
        headers=csrf,
    ).json()
    _aprovar(cliente, csrf, a)
    hoje = datetime.now(UTC).date()
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).one()
    z.aprovado_em = datetime.now(UTC) - timedelta(days=30)
    e = sessao.get(ExcecaoDeTecnologia, f["tecnologias"][0]["excecao"]["id"])
    e.valida_ate = hoje - timedelta(days=1)
    sessao.flush()
    selo = _ficha(cliente, a)["selo"]
    assert selo["estado"] == "verificar"
    assert any("Exceção de" in m for m in selo["motivos"])


def test_excecao_renovada_nao_derruba(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    corpo = {"tecnologia_id": t["id"], "justificativa": "Migração planejada para 2027"}
    f = cliente.post(
        f"/api/ativos/{a['id']}/excecoes", json={**corpo, "valida_ate": LONGE}, headers=csrf
    ).json()
    _aprovar(cliente, csrf, a)
    hoje = datetime.now(UTC).date()
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).one()
    z.aprovado_em = datetime.now(UTC) - timedelta(days=30)
    e = sessao.get(ExcecaoDeTecnologia, f["tecnologias"][0]["excecao"]["id"])
    e.valida_ate = hoje - timedelta(days=1)
    sessao.flush()
    r = cliente.post(
        f"/api/ativos/{a['id']}/excecoes", json={**corpo, "valida_ate": LONGE}, headers=csrf
    )
    assert r.status_code == 201, r.text
    assert r.json()["selo"]["estado"] == "aprovado"


def _envelhecer(sessao, a, t, *, aprovacao_ha=30, suporte_ha=10):
    """O tempo passa sem ninguém editar: a data do fabricante chega depois da aprovação."""
    hoje = datetime.now(UTC)
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).one()
    z.aprovado_em = hoje - timedelta(days=aprovacao_ha)
    sessao.get(Tecnologia, t["id"]).fim_suporte_padrao = (hoje - timedelta(days=suporte_ha)).date()
    sessao.flush()


def test_tecnologia_que_venceu_com_o_tempo_derruba(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    _aprovar(cliente, csrf, a)
    _envelhecer(sessao, a, t)
    selo = _ficha(cliente, a)["selo"]
    assert selo["estado"] == "verificar"
    assert "ficou sem suporte do fabricante" in selo["motivos"][0]


def test_tecnologia_vencida_com_excecao_valida_nao_derruba(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    cliente.post(
        f"/api/ativos/{a['id']}/excecoes",
        json={
            "tecnologia_id": t["id"],
            "valida_ate": LONGE,
            "justificativa": "Migração planejada para 2027",
        },
        headers=csrf,
    )
    _aprovar(cliente, csrf, a)
    _envelhecer(sessao, a, t)
    assert _ficha(cliente, a)["selo"]["estado"] == "aprovado"


def test_tecnologia_de_ativo_so_em_saas_nao_derruba(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    f = _ficha(cliente, a)
    cliente.put(
        f"/api/ativos/{a['id']}/hospedagem",
        json={"versao": f["versao"], "hospedagens": ["saas"], "hospedagem_confirmada": True},
        headers=csrf,
    )
    _aprovar(cliente, csrf, a)
    _envelhecer(sessao, a, t)
    assert _ficha(cliente, a)["selo"]["estado"] == "aprovado"


def test_prazo_vencido_derruba(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    _aprovar(cliente, csrf, a)
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).one()
    z.aprovado_em = datetime.now(UTC) - timedelta(days=800)
    sessao.flush()
    selo = _ficha(cliente, a)["selo"]
    assert selo["estado"] == "verificar"
    assert "Prazo de renovação vencido" in selo["motivos"][0]
    assert selo["dias_para_vencer"] < 0


def test_alterar_o_principal_derruba_o_modulo(cliente, csrf, area):
    pai = _sem_divergencia(cliente, csrf, area)
    filho = apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=["nao_sei", "nao_sei", "nao_sei", "nao_sei"],
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    f = _ficha(cliente, pai)
    cliente.put(
        f"/api/ativos/{pai['id']}/hospedagem",
        json={"versao": f["versao"], "hospedagens": ["onprem"], "hospedagem_confirmada": True},
        headers=csrf,
    )
    assert _aprovar(cliente, csrf, filho).status_code == 200
    # Mudar onde o principal roda, que já estava dito, derruba o do módulo (§12.2).
    f = _ficha(cliente, pai)
    cliente.put(
        f"/api/ativos/{pai['id']}/hospedagem",
        json={"versao": f["versao"], "hospedagens": ["azure"], "hospedagem_confirmada": True},
        headers=csrf,
    )
    selo = _ficha(cliente, filho)["selo"]
    assert selo["estado"] == "verificar"
    assert f"Sistema principal {pai['nome']} alterado" in selo["motivos"][0]


# -- bloqueios ---------------------------------------------------------------------


def _com_divergencia(cliente, csrf, area):
    """Criticidade Alta com tolerância de uma semana."""
    a = _sem_divergencia(cliente, csrf, area)
    return _paisagem(cliente, csrf, a, criticidade="Alta", tolerancia="Até 1 semana")


def test_f5_divergencia_aberta_bloqueia_com_409(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    r = _aprovar(cliente, csrf, f)
    assert r.status_code == 409
    assert r.json()["detalhe"] == "Bloqueado: divergências abertas"
    assert f["selo"]["bloqueio"] == "Bloqueado: divergências abertas"


def test_descontinuado_nao_recebe_selo(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    cliente.post(f"/api/ativos/{a['id']}/desativacao", json={"versao": a["versao"]}, headers=csrf)
    r = _aprovar(cliente, csrf, a)
    assert r.status_code == 409
    assert "descontinuado" in r.json()["detalhe"]


def test_na_fila_nao_recebe_selo(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).modelo_gestao = None
    sessao.flush()
    r = _aprovar(cliente, csrf, a)
    assert r.status_code == 409
    assert "fila" in r.json()["detalhe"]


# -- divergências pela API ----------------------------------------------------------


def test_divergencia_aparece_na_ficha_e_na_rota(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    [d] = f["divergencias"]
    assert d["id"] == "crit-tol"
    assert d["fontes"]
    assert [o["id"] for o in d["opcoes_de_correcao"]] == ["criticidade", "tolerancia"]
    assert cliente.get(f"/api/ativos/{f['id']}/divergencias").json() == f["divergencias"]


def test_justificar_tira_da_lista_e_libera_o_selo(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    [d] = f["divergencias"]
    r = _resolver(cliente, csrf, f, d)
    assert r.status_code == 200, r.text
    assert r.json()["divergencias"] == []
    assert _aprovar(cliente, csrf, f).status_code == 200


def test_justificativa_curta_e_422(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    r = _resolver(cliente, csrf, f, f["divergencias"][0], justificativa="curta")
    assert r.status_code == 422


def test_assinatura_antiga_e_409(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    d = dict(f["divergencias"][0], assinatura="outra")
    assert _resolver(cliente, csrf, f, d).status_code == 409


def test_resolver_o_que_nao_esta_aberto_e_409(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    [d] = f["divergencias"]
    _resolver(cliente, csrf, f, d)
    assert _resolver(cliente, csrf, f, d).status_code == 409


def test_divergencia_reabre_quando_os_dados_mudam(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    _resolver(cliente, csrf, f, f["divergencias"][0])
    f2 = _paisagem(cliente, csrf, f, tolerancia="Mais de 1 semana")
    assert [d["id"] for d in f2["divergencias"]] == ["crit-tol"]
    assert f2["divergencias"][0]["assinatura"] == "Alta|Mais de 1 semana"


def test_divergencia_nova_derruba_selo_aprovado(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    _resolver(cliente, csrf, f, f["divergencias"][0])
    _aprovar(cliente, csrf, f)
    selo = _paisagem(cliente, csrf, f, tolerancia="Mais de 1 semana")["selo"]
    assert any("Divergência entre fontes em aberto" in m for m in selo["motivos"])


def test_corrigir_campo_some_com_a_divergencia_e_entra_no_historico(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    r = cliente.post(
        f"/api/ativos/{f['id']}/divergencias/crit-tol/correcao",
        json={"opcao": "tolerancia"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["divergencias"] == []
    assert r.json()["paisagem"]["tolerancia"] == "Até 4 horas"
    textos = [i["texto"] for i in cliente.get(f"/api/ativos/{f['id']}/historico").json()]
    assert any("Divergência corrigida" in t for t in textos)


def test_corrigir_depois_de_aprovar_derruba_o_selo(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    _resolver(cliente, csrf, f, f["divergencias"][0])
    _aprovar(cliente, csrf, f)
    f2 = _paisagem(cliente, csrf, f, tolerancia="Mais de 1 semana")
    r = cliente.post(
        f"/api/ativos/{f['id']}/divergencias/crit-tol/correcao",
        json={"opcao": "tolerancia"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["selo"]["estado"] == "verificar"
    assert f2["versao"] < r.json()["versao"]


def test_corrigir_resposta_de_quem_sustenta(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    x = sessao.get(Ativo, a["id"])
    x.modelo_gestao = "fornecedor"
    x.gestao_confirmada = True
    sessao.flush()
    versao = next(
        p["versao"]
        for c in _ficha(cliente, a)["camadas"]
        for p in c["perguntas"]
        if p["id"] == "o2"
    )
    r = cliente.put(
        f"/api/ativos/{a['id']}/respostas/o2",
        json={"valor": "Equipe interna da Aegea", "nao_sei": False, "versao": versao},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert "gest-o2" in [d["id"] for d in r.json()["divergencias"]]
    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/gest-o2/correcao",
        json={"opcao": "o2"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert "gest-o2" not in [d["id"] for d in r.json()["divergencias"]]
    o2 = next(p for c in r.json()["camadas"] for p in c["perguntas"] if p["id"] == "o2")
    assert o2["resposta"] == "Fornecedor do produto"


def test_correcao_que_muda_a_classificacao_reclassifica_na_hora(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=["nao", "nao_sei", "nao_sei", "nao_sei"])
    f = _paisagem(cliente, csrf, a, criticidade="Alta")
    assert "tri0" in [d["id"] for d in f["divergencias"]]
    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/tri0/correcao",
        json={"opcao": "triagem"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["reclassificacao_pendente"] is None
    assert "tri0" not in [d["id"] for d in r.json()["divergencias"]]
    t = sessao.scalars(select(Triagem).where(Triagem.ativo_id == a["id"], Triagem.vigente)).one()
    assert t.respostas[0] == "sim"


def test_opcao_inexistente_e_422(cliente, csrf, area):
    f = _com_divergencia(cliente, csrf, area)
    r = cliente.post(
        f"/api/ativos/{f['id']}/divergencias/crit-tol/correcao",
        json={"opcao": "inventada"},
        headers=csrf,
    )
    assert r.status_code == 422


# -- permissões --------------------------------------------------------------------


def _responsavel(sessao, usuario):
    p = Pessoa(nome=f"Pessoa {apoio.sufixo()}", usuario_id=usuario.id, versao=1)
    sessao.add(p)
    sessao.flush()
    return p


def _com_owner(cliente, csrf, area, sessao, *, gestao="ti"):
    """Um ativo cujo Owner é uma conta com o perfil Owner; devolve o ativo e a conta."""
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    a = _sem_divergencia(cliente, csrf, area)
    x = sessao.get(Ativo, a["id"])
    x.modelo_gestao = gestao
    x.owner_id = _responsavel(sessao, u).id
    sessao.flush()
    return a, u


def _papel_gravado(sessao, a):
    return sessao.scalars(
        select(SeloAprovacao.papel_do_aprovador).where(SeloAprovacao.ativo_id == a["id"])
    ).one()


def test_comum_nao_aprova(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _ficha(cliente, a)["selo"]["pode_aprovar"] is False
    assert _aprovar(cliente, h, a).status_code == 403


@pytest.mark.parametrize("gestao", ["ti", "isolada"])
def test_ca279_responsavel_tecnico_ou_de_negocio_nao_aprova(cliente, csrf, area, sessao, gestao):
    """Os responsáveis são informação: nem o técnico (na TI) nem o de negócio (fora) aprovam."""
    tec = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    neg = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    a = _sem_divergencia(cliente, csrf, area)
    x = sessao.get(Ativo, a["id"])
    x.modelo_gestao = gestao
    x.responsavel_tecnico_id = _responsavel(sessao, tec).id
    x.responsavel_negocio_id = _responsavel(sessao, neg).id
    sessao.flush()
    for conta in (tec, neg):
        h = apoio.entra(cliente, conta)
        assert _ficha(cliente, a)["selo"]["pode_aprovar"] is False
        r = _aprovar(cliente, h, a)
        assert r.status_code == 403, r.text
        assert r.json()["detalhe"] == (
            "Só o Owner deste ativo, ou um superusuário, aprova o selo. "
            "Peça a um deles a conferência da ficha."
        )


@pytest.mark.parametrize("gestao", ["ti", "isolada"])
def test_ca279_o_owner_do_ativo_aprova_dentro_e_fora_da_ti(cliente, csrf, area, sessao, gestao):
    a, u = _com_owner(cliente, csrf, area, sessao, gestao=gestao)
    h = apoio.entra(cliente, u)
    assert _ficha(cliente, a)["selo"]["pode_aprovar"] is True
    r = _aprovar(cliente, h, a)
    assert r.status_code == 200, r.text
    assert _papel_gravado(sessao, a) == "Owner"
    assert r.json()["selo"]["aprovado_por"] == u.nome


def test_ca279_owner_de_outro_ativo_nao_aprova(cliente, csrf, area, sessao):
    _outro, u = _com_owner(cliente, csrf, area, sessao)
    a = _sem_divergencia(cliente, csrf, area)
    h = apoio.entra(cliente, u)
    assert _aprovar(cliente, h, a).status_code == 403


def test_ca279_quem_perdeu_o_perfil_nao_aprova(cliente, csrf, area, sessao):
    a, u = _com_owner(cliente, csrf, area, sessao)
    u.papel_id = sessao.scalars(select(Papel.id).where(Papel.codigo == "comum")).one()
    sessao.flush()
    limpar_todos()
    h = apoio.entra(cliente, u)
    assert _ficha(cliente, a)["selo"]["pode_aprovar"] is False
    assert _aprovar(cliente, h, a).status_code == 403


def test_superusuario_que_nao_e_o_owner_aprova_como_contingencia(cliente, csrf, area, sessao):
    a, _u = _com_owner(cliente, csrf, area, sessao)
    h = apoio.entra_com_papel(cliente, sessao)
    assert _aprovar(cliente, h, a).status_code == 200
    assert _papel_gravado(sessao, a) == "plataforma"


def test_o_aprovador_da_ficha_e_o_owner(cliente, csrf, area, sessao):
    a, _u = _com_owner(cliente, csrf, area, sessao, gestao="isolada")
    dono = sessao.get(Pessoa, sessao.get(Ativo, a["id"]).owner_id)
    assert _ficha(cliente, a)["selo"]["aprovador"] == {
        "nome": dono.nome,
        "papel": "Owner",
        "sem_acesso": False,
    }


def test_owner_sem_conta_aparece_na_ficha_sem_acesso(cliente, csrf, area, sessao):
    p = Pessoa(nome=f"Pessoa {apoio.sufixo()}", versao=1)
    sessao.add(p)
    sessao.flush()
    a = _sem_divergencia(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).owner_id = p.id
    sessao.flush()
    aprovador = _ficha(cliente, a)["selo"]["aprovador"]
    assert (aprovador["nome"], aprovador["papel"], aprovador["sem_acesso"]) == (
        p.nome,
        "Owner",
        True,
    )


@pytest.mark.parametrize("estado", ["sem_perfil", "vencida", "desativada"])
def test_owner_cuja_conta_nao_pode_ser_owner_aparece_sem_acesso(
    cliente, csrf, area, sessao, estado
):
    a, u = _com_owner(cliente, csrf, area, sessao)
    if estado == "sem_perfil":
        u.papel_id = sessao.scalar(select(Papel.id).where(Papel.codigo == "comum"))
    elif estado == "vencida":
        u.acesso_expira_em = date.today() - timedelta(days=1)
    else:
        u.ativo = False
    sessao.flush()
    assert _ficha(cliente, a)["selo"]["aprovador"]["sem_acesso"] is True


def test_superusuario_que_e_o_owner_aprova_como_owner(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    su = apoio.usuario_com_papel(sessao, "superusuario")
    sessao.get(Ativo, a["id"]).owner_id = _responsavel(sessao, su).id
    sessao.flush()
    h = apoio.entra(cliente, su)
    assert _aprovar(cliente, h, a).status_code == 200
    assert _papel_gravado(sessao, a) == "Owner"

def test_resolver_pede_bandeira_e_edicao(cliente, csrf, area, sessao):
    f = _com_divergencia(cliente, csrf, area)
    [d] = f["divergencias"]
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _resolver(cliente, h, f, d).status_code == 403
    assert (
        cliente.post(
            f"/api/ativos/{f['id']}/divergencias/crit-tol/correcao",
            json={"opcao": "tolerancia"},
            headers=h,
        ).status_code
        == 403
    )


def test_leitura_ve_divergencia_e_selo(cliente, csrf, area, sessao):
    f = _com_divergencia(cliente, csrf, area)
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"/api/ativos/{f['id']}/divergencias").status_code == 200
    assert cliente.get(f"/api/ativos/{f['id']}/selo").status_code == 200


def test_sem_sessao_e_401(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    cliente.cookies.clear()
    assert cliente.get(f"/api/ativos/{a['id']}/selo").status_code == 401


@pytest.mark.papeis_do_banco
def test_a_aplicacao_nao_apaga_nem_altera_os_fatos(sessao):
    for tabela in ("selo_aprovacao", "selo_quebra", "divergencia_resolvida"):
        for direito in ("DELETE", "UPDATE"):
            assert (
                sessao.scalar(select(func.has_table_privilege("painel_app", tabela, direito)))
                is False
            )
        assert sessao.scalar(select(func.has_table_privilege("painel_app", tabela, "INSERT")))


def test_ficha_diz_quem_pode_justificar(cliente, csrf, area, sessao):
    a = _sem_divergencia(cliente, csrf, area)
    assert _ficha(cliente, a)["permissoes"]["resolver_divergencia"] is True
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert _ficha(cliente, a)["permissoes"]["resolver_divergencia"] is False


def test_salvar_dependencias_sem_mudar_nada_nao_derruba(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    b = _sem_divergencia(cliente, csrf, area)
    ligacao = {"tipo": "infra", "origem_id": b["id"], "destino_id": a["id"]}

    def salvar():
        f = _ficha(cliente, a)
        r = cliente.put(
            f"/api/ativos/{a['id']}/dependencias",
            json={"versao": f["versao"], "ligacoes": [ligacao]},
            headers=csrf,
        )
        assert r.status_code == 200, r.text
        return r.json()

    salvar()
    _aprovar(cliente, csrf, a)
    assert salvar()["selo"]["estado"] == "aprovado"


def test_descontinuar_o_principal_derruba_o_modulo(cliente, csrf, area):
    pai = _sem_divergencia(cliente, csrf, area)
    filho = apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=["nao_sei", "nao_sei", "nao_sei", "nao_sei"],
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    _aprovar(cliente, csrf, filho)
    f = _ficha(cliente, pai)
    r = cliente.post(
        f"/api/ativos/{pai['id']}/desativacao", json={"versao": f["versao"]}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert _ficha(cliente, filho)["selo"]["estado"] == "verificar"


def test_prazo_conta_pela_data_em_utc_qualquer_que_seja_o_fuso_da_conexao():
    # 00:30 UTC do dia 11 é ainda dia 10 em Brasília: o prazo não pode depender disso.
    em_brasilia = datetime(2026, 1, 10, 21, 30, tzinfo=timezone(timedelta(hours=-3)))
    assert avaliar(em_brasilia, 12, HOJE).vence_em == date(2027, 1, 11)


def test_editar_nao_repete_a_mudanca_no_historico(cliente, csrf, area):
    a = _sem_divergencia(cliente, csrf, area)
    _aprovar(cliente, csrf, a)
    _paisagem(cliente, csrf, a, cmdb_codigo="CI-1")
    textos = [i["texto"] for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()]
    assert "Código na CMDB alterado" not in textos


def test_mudanca_que_veio_de_fora_da_ficha_entra_no_historico(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _sem_divergencia(cliente, csrf, area)
    _ligar(cliente, csrf, a, t)
    _aprovar(cliente, csrf, a)
    cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fim_suporte_padrao": PASSADO},
        headers=csrf,
    )
    textos = [i["texto"] for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()]
    assert any("Data de fim de suporte de" in x for x in textos)


@pytest.mark.parametrize("profundidade", ["basica", "intermediaria", "profunda"])
def test_ca3_o_selo_vale_12_meses_em_qualquer_profundidade(
    cliente, csrf, area, sessao, profundidade
):
    """Prazo único (decisão do dono do produto, 11/12/2026): a Profunda deixou de ter 6 meses."""
    a = _sem_divergencia(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).profundidade = profundidade
    sessao.flush()

    selo = _aprovar(cliente, csrf, a).json()["selo"]

    assert (selo["estado"], selo["meses_de_validade"]) == ("aprovado", 12)
