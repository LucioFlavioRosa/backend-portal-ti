"""O catálogo pela API: E1 a E8, I7, ligação a ativo, exceção, radar (K2) e permissões."""

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import AtivoAuditoria, Tecnologia
from app.configuracao import obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
HOJE = datetime.now(UTC).date()
LONGE = (HOJE + timedelta(days=2000)).isoformat()
PASSADO = (HOJE - timedelta(days=400)).isoformat()
FUTURO = (HOJE + timedelta(days=30)).isoformat()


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
def csrf(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


@pytest.fixture
def area(sessao):
    return apoio.area(sessao)


def _corpo(**ajustes):
    return {
        "tipo": "banco",
        "fabricante": "Fabricante de Teste",
        "produto": f"Banco {apoio.sufixo()}",
        "versao": "2019",
        "fim_suporte_padrao": LONGE,
        "fonte_da_data": "página do fabricante",
        **ajustes,
    }


def _cadastrar(cliente, csrf, **ajustes):
    r = cliente.post("/api/tecnologias", json=_corpo(**ajustes), headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()


def _ligar(cliente, csrf, ficha, *tecnologias):
    return cliente.put(
        f"/api/ativos/{ficha['id']}/tecnologias",
        json={"versao": ficha["versao"], "tecnologias": [t["id"] for t in tecnologias]},
        headers=csrf,
    )


def _radar(cliente, csrf, tec, radar, fonte="Arquitetura, comitê de 10/11"):
    r = cliente.put(
        f"/api/tecnologias/{tec['id']}/radar",
        json={"versao_registro": tec["versao_registro"], "radar": radar, "fonte": fonte},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return r.json()


def _hospedar(cliente, csrf, ficha, *hospedagens):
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


# -- cadastro -------------------------------------------------------------------------


def test_e8_cadastro_sai_com_situacao_e_proposta(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    assert t["situacao"] == "suportado"
    assert t["radar"] == "adotar"
    assert t["radar_fonte"] == "Proposta"
    assert t["radar_decidido_em"] is None
    assert t["n_ativos"] == 0
    assert t["nome"].endswith("2019 (Fabricante de Teste)")


def test_proposta_olha_as_outras_versoes_do_produto(cliente, csrf):
    produto = f"Banco {apoio.sufixo()}"
    _cadastrar(cliente, csrf, produto=produto, versao="2030", fim_suporte_padrao=LONGE)
    anterior = (HOJE + timedelta(days=900)).isoformat()
    t = _cadastrar(cliente, csrf, produto=produto, versao="2020", fim_suporte_padrao=anterior)
    assert t["radar"] == "manter"


def test_sem_data_nao_propoe(cliente, csrf):
    t = _cadastrar(cliente, csrf, fim_suporte_padrao=None)
    assert t["situacao"] == "desconhecida"
    assert t["radar"] is None
    assert t["radar_fonte"] is None


@pytest.mark.parametrize(
    "ajuste,frase",
    [
        ({"produto": " "}, "Informe produto e versão."),
        ({"versao": ""}, "Informe produto e versão."),
        ({"fonte_da_data": " "}, "fonte da data"),
        ({"fim_suporte_estendido": "2020-01-01"}, "antes do padrão"),
        ({"tipo": "inventado"}, "tipo"),
    ],
)
def test_e1_a_e4_e_e6_invalido_nao_cria_linha(cliente, csrf, sessao, ajuste, frase):
    antes = sessao.scalar(select(func.count()).select_from(Tecnologia))
    r = cliente.post("/api/tecnologias", json=_corpo(**ajuste), headers=csrf)
    assert r.status_code == 422, r.text
    assert frase in r.json()["detalhe"]
    assert sessao.scalar(select(func.count()).select_from(Tecnologia)) == antes


def test_e5_i7_duplicado_com_espaco_e_caixa_e_409(cliente, csrf):
    produto = f"Sql Server {apoio.sufixo()}"
    _cadastrar(cliente, csrf, produto=produto, versao="2019")
    r = cliente.post(
        "/api/tecnologias",
        json=_corpo(produto=f"  {produto.upper()} ", versao=" 2019 "),
        headers=csrf,
    )
    assert r.status_code == 409
    assert r.json()["detalhe"] == f"{produto} 2019 (Fabricante de Teste) já está no catálogo."


def test_pre_checagem_avisa_duplicado_e_nome_de_ativo(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    r = cliente.post(
        "/api/tecnologias/pre-checagem",
        json={"produto": t["produto"], "versao": t["versao"]},
        headers=csrf,
    )
    assert "já está no catálogo" in r.json()["duplicado"]
    assert r.json()["nome_de_ativo"] is None
    r = cliente.post(
        "/api/tecnologias/pre-checagem", json={"produto": a["nome"], "versao": "1"}, headers=csrf
    )
    assert r.json()["duplicado"] is None
    assert a["nome"] in r.json()["nome_de_ativo"]
    assert "só a versão" in r.json()["nome_de_ativo"]


def test_lista_filtra_e_conta_quem_usa(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    sem = _cadastrar(cliente, csrf, tipo="so", fim_suporte_padrao=PASSADO)
    a = apoio.registrar(cliente, csrf, area.id)
    assert _ligar(cliente, csrf, a, t).status_code == 200

    def ids(**query):
        return {x["id"] for x in cliente.get("/api/tecnologias", params=query).json()}

    assert t["id"] in ids() and sem["id"] in ids()
    assert ids(tipo="so") >= {sem["id"]} and t["id"] not in ids(tipo="so")
    assert sem["id"] in ids(situacao="sem") and t["id"] not in ids(situacao="sem")
    assert t["id"] in ids(radar="adotar") and sem["id"] not in ids(radar="adotar")
    assert ids(q=t["produto"].lower()) == {t["id"]}
    achada = next(x for x in cliente.get("/api/tecnologias").json() if x["id"] == t["id"])
    assert achada["n_ativos"] == 1


def test_detalhe_traz_quem_usa(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    _ligar(cliente, csrf, a, t)
    r = cliente.get(f"/api/tecnologias/{t['id']}").json()
    assert [x["id"] for x in r["ativos"]] == [a["id"]]
    assert r["ativos"][0]["excecao_ate"] is None


def test_detalhe_inexistente_e_404(cliente, csrf):
    r = cliente.get("/api/tecnologias/00000000-0000-4000-8000-000000000000")
    assert r.status_code == 404


# -- edição ---------------------------------------------------------------------------


def test_editar_data_recalcula_situacao_e_proposta(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fim_suporte_padrao": PASSADO},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == "sem"
    assert r.json()["radar"] == "proibido"
    assert r.json()["radar_fonte"] == "Proposta"
    assert r.json()["selos_que_mudam"] == 0


def test_editar_data_nao_mexe_no_radar_decidido(cliente, csrf):
    t = _radar(cliente, csrf, _cadastrar(cliente, csrf), "manter")
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fim_suporte_padrao": PASSADO},
        headers=csrf,
    )
    assert r.json()["radar"] == "manter"
    assert r.json()["radar_fonte"] == "Arquitetura, comitê de 10/11"


def test_editar_com_versao_antiga_e_409(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": 99, "fim_suporte_padrao": PASSADO},
        headers=csrf,
    )
    assert r.status_code == 409


def test_editar_apagando_a_fonte_e_422(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fonte_da_data": " "},
        headers=csrf,
    )
    assert r.status_code == 422


def test_editar_estendido_antes_do_padrao_e_422(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fim_suporte_estendido": "2020-01-01"},
        headers=csrf,
    )
    assert r.status_code == 422


# -- radar -----------------------------------------------------------------------------


def test_radar_registra_a_decisao_e_avisa_quem_usa(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    _ligar(cliente, csrf, a, t)
    d = _radar(cliente, csrf, t, "evitar")
    assert d["radar"] == "evitar"
    assert d["radar_decidido_em"]
    itens = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert any("definido pela Arquitetura: Evitar" in i["texto"] for i in itens)


def test_radar_inexistente_e_422(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    r = cliente.put(
        f"/api/tecnologias/{t['id']}/radar",
        json={"versao_registro": t["versao_registro"], "radar": "x"},
        headers=csrf,
    )
    assert r.status_code == 422


def test_k2_radar_decidido_recalcula_o_risco_do_ativo(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    ligada = _ligar(cliente, csrf, a, t).json()
    assert ligada["suporte"]["radar"] == "adotar"
    _radar(cliente, csrf, t, "evitar")
    assert cliente.get(f"/api/ativos/{a['id']}").json()["suporte"]["radar"] == "evitar"


# -- ligar a ativo ----------------------------------------------------------------------


def test_ligar_mostra_na_ficha_com_a_situacao_e_responde_a_camada_1(cliente, csrf, area):
    t = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSADO)
    a = apoio.registrar(cliente, csrf, area.id)
    campos = {c["chave"]: c["situacao"] for c in a["camada_1"]}
    # Fora da completude por padrão (o modal não pergunta tecnologias); ligar continua valendo.
    assert campos["tecnologias"] == "na"
    assert a["suporte"]["situacao"] == "sem-dado"
    r = _ligar(cliente, csrf, a, t)
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["tecnologias"][0]["nome"] == t["nome"]
    assert f["tecnologias"][0]["situacao"] == "sem"
    assert f["tecnologias"][0]["origem"] == "pessoa"
    assert f["suporte"]["situacao"] == "sem"
    # Ligada, aparece na ficha; o campo continua fora da completude (padrão desligado).
    assert {c["chave"]: c["situacao"] for c in f["camada_1"]}["tecnologias"] == "na"
    assert f["versao"] == a["versao"] + 1


def test_desligar_tira_e_a_trilha_registra(cliente, csrf, area, sessao):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    a2 = _ligar(cliente, csrf, a, t).json()
    f = _ligar(cliente, csrf, a2).json()
    assert f["tecnologias"] == []
    campos = list(
        sessao.scalars(
            select(AtivoAuditoria.campo).where(
                AtivoAuditoria.ativo_id == a["id"], AtivoAuditoria.tabela == "ativo_tecnologia"
            )
        )
    )
    assert sorted(campos) == ["delete", "insert"]


def test_f2_so_saas_recusa_ligar(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    a2 = _hospedar(cliente, csrf, a, "saas")
    r = _ligar(cliente, csrf, a2, t)
    assert r.status_code == 422
    assert "SaaS" in r.json()["detalhe"]
    assert a2["suporte"]["situacao"] == "na"


def test_f3_modulo_recusa_ligar(cliente, csrf, area):
    pai = apoio.registrar(cliente, csrf, area.id)
    t = _cadastrar(cliente, csrf)
    filho = apoio.registrar(
        cliente,
        csrf,
        area.id,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    r = _ligar(cliente, csrf, filho, t)
    assert r.status_code == 422
    assert "Módulo" in r.json()["detalhe"]


def test_tecnologia_inexistente_e_422(cliente, csrf, area):
    a = apoio.registrar(cliente, csrf, area.id)
    r = _ligar(cliente, csrf, a, {"id": "00000000-0000-4000-8000-000000000000"})
    assert r.status_code == 422


def test_ligar_com_versao_antiga_e_409(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    r = cliente.put(
        f"/api/ativos/{a['id']}/tecnologias",
        json={"versao": 99, "tecnologias": [t["id"]]},
        headers=csrf,
    )
    assert r.status_code == 409


def _antigo(sessao, ativo_id):
    """O ativo foi registrado antes da decisão: no teste, tudo acontece no mesmo dia."""
    from app.banco.tabelas_ativos import Ativo

    a = sessao.get(Ativo, ativo_id)
    a.criado_em = datetime(2020, 1, 1, tzinfo=UTC)
    sessao.flush()


def _novo(sessao, ativo_id):
    from app.banco.tabelas_ativos import Ativo

    a = sessao.get(Ativo, ativo_id)
    a.criado_em = datetime.now(UTC) + timedelta(days=1)
    sessao.flush()


def test_proibido_bloqueia_ativo_novo(cliente, csrf, area, sessao):
    t = _radar(cliente, csrf, _cadastrar(cliente, csrf), "proibido")
    a = apoio.registrar(cliente, csrf, area.id)
    _novo(sessao, a["id"])
    r = _ligar(cliente, csrf, a, t)
    assert r.status_code == 409
    assert "proibida" in r.json()["detalhe"]


def test_proibido_nao_bloqueia_ativo_antigo(cliente, csrf, area, sessao):
    t = _radar(cliente, csrf, _cadastrar(cliente, csrf), "proibido")
    a = apoio.registrar(cliente, csrf, area.id)
    _antigo(sessao, a["id"])
    assert _ligar(cliente, csrf, a, t).status_code == 200


def test_proposta_de_proibido_nao_bloqueia(cliente, csrf, area, sessao):
    t = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSADO)
    assert t["radar"] == "proibido"
    a = apoio.registrar(cliente, csrf, area.id)
    _novo(sessao, a["id"])
    assert _ligar(cliente, csrf, a, t).status_code == 200


def test_excecao_libera_o_proibido(cliente, csrf, area, sessao):
    t = _radar(cliente, csrf, _cadastrar(cliente, csrf), "proibido")
    a = apoio.registrar(cliente, csrf, area.id)
    _novo(sessao, a["id"])
    r = cliente.post(
        f"/api/ativos/{a['id']}/excecoes",
        json={"tecnologia_id": t["id"], "valida_ate": FUTURO, "justificativa": "Migração em 2027"},
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    assert _ligar(cliente, csrf, a, t).status_code == 200


def test_quem_ja_estava_ligado_nao_e_barrado_ao_salvar_de_novo(cliente, csrf, area, sessao):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    _novo(sessao, a["id"])
    a2 = _ligar(cliente, csrf, a, t).json()
    t2 = cliente.get(f"/api/tecnologias/{t['id']}").json()
    _radar(cliente, csrf, t2, "proibido")
    assert _ligar(cliente, csrf, a2, t).status_code == 200


# -- exceção ----------------------------------------------------------------------------


def _excecao(cliente, csrf, ativo, tec, **ajustes):
    return cliente.post(
        f"/api/ativos/{ativo['id']}/excecoes",
        json={
            "tecnologia_id": tec["id"],
            "valida_ate": FUTURO,
            "justificativa": "Migração planejada para 2027",
            **ajustes,
        },
        headers=csrf,
    )


def test_excecao_tira_da_conta_do_risco_e_revogar_volta(cliente, csrf, area):
    t = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSADO)
    a = apoio.registrar(cliente, csrf, area.id)
    _ligar(cliente, csrf, a, t)
    f = _excecao(cliente, csrf, a, t).json()
    assert f["suporte"]["situacao"] == "excecao"
    excecao = f["tecnologias"][0]["excecao"]
    assert excecao["valida_ate"] == FUTURO
    assert excecao["aceita_por"]
    d = cliente.get(f"/api/tecnologias/{t['id']}").json()
    assert d["ativos"][0]["excecao_ate"] == FUTURO
    r = cliente.delete(f"/api/ativos/{a['id']}/excecoes/{excecao['id']}", headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["suporte"]["situacao"] == "sem"
    assert r.json()["tecnologias"][0]["excecao"] is None
    textos = [i["texto"] for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()]
    assert any("aceita por" in x for x in textos)
    assert any("revogada por" in x for x in textos)


def test_excecao_vencida_nao_vale(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import ExcecaoDeTecnologia

    t = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSADO)
    a = apoio.registrar(cliente, csrf, area.id)
    _ligar(cliente, csrf, a, t)
    f = _excecao(cliente, csrf, a, t).json()
    e = sessao.get(ExcecaoDeTecnologia, f["tecnologias"][0]["excecao"]["id"])
    e.valida_ate = date(2020, 1, 1)
    sessao.flush()
    agora = cliente.get(f"/api/ativos/{a['id']}").json()
    assert agora["suporte"]["situacao"] == "sem"


@pytest.mark.parametrize(
    "ajuste",
    [{"justificativa": "curta"}, {"valida_ate": "2020-01-01"}],
)
def test_excecao_invalida_e_422(cliente, csrf, area, ajuste):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    assert _excecao(cliente, csrf, a, t, **ajuste).status_code == 422


def test_duas_excecoes_validas_e_409(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    assert _excecao(cliente, csrf, a, t).status_code == 201
    assert _excecao(cliente, csrf, a, t).status_code == 409


def test_revogar_de_outro_ativo_e_404_e_revogar_duas_vezes_tambem(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    b = apoio.registrar(cliente, csrf, area.id)
    _ligar(cliente, csrf, a, t)
    eid = _excecao(cliente, csrf, a, t).json()["tecnologias"][0]["excecao"]["id"]
    assert cliente.delete(f"/api/ativos/{b['id']}/excecoes/{eid}", headers=csrf).status_code == 404
    assert cliente.delete(f"/api/ativos/{a['id']}/excecoes/{eid}", headers=csrf).status_code == 200
    assert cliente.delete(f"/api/ativos/{a['id']}/excecoes/{eid}", headers=csrf).status_code == 404


def test_ativo_desativado_nao_conta_como_uso(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    a2 = _ligar(cliente, csrf, a, t).json()
    r = cliente.post(
        f"/api/ativos/{a['id']}/desativacao", json={"versao": a2["versao"]}, headers=csrf
    )
    assert r.status_code == 200, r.text
    achada = next(x for x in cliente.get("/api/tecnologias").json() if x["id"] == t["id"])
    assert achada["n_ativos"] == 0
    assert cliente.get(f"/api/tecnologias/{t['id']}").json()["n_ativos"] == 0


@pytest.mark.papeis_do_banco
def test_a_aplicacao_so_apaga_a_ligacao(sessao):
    """A suíte roda como superusuário: sem isto, a falta do direito só apareceria implantado."""

    def pode(tabela):
        return sessao.scalar(select(func.has_table_privilege("painel_app", tabela, "DELETE")))

    assert pode("ativo_tecnologia") is True
    assert pode("tecnologia") is False
    assert pode("excecao_de_tecnologia") is False


# -- permissões -------------------------------------------------------------------------


def _nao_cadastra_nem_decide_radar(cliente, h, t) -> None:
    assert cliente.post("/api/tecnologias", json=_corpo(), headers=h).status_code == 403
    pre = {"produto": "x", "versao": "1"}
    assert cliente.post("/api/tecnologias/pre-checagem", json=pre, headers=h).status_code == 403
    edicao = {"versao_registro": t["versao_registro"]}
    assert cliente.patch(f"/api/tecnologias/{t['id']}", json=edicao, headers=h).status_code == 403
    radar = {"versao_registro": t["versao_registro"], "radar": "evitar"}
    assert (
        cliente.put(f"/api/tecnologias/{t['id']}/radar", json=radar, headers=h).status_code == 403
    )


def test_comum_nao_cadastra_nem_decide_radar_nem_aceita_excecao(cliente, sessao, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    _nao_cadastra_nem_decide_radar(cliente, h, t)
    assert _excecao(cliente, h, a, t).status_code == 403


def test_owner_aceita_excecao_do_proprio_ativo_e_nao_mexe_no_catalogo(cliente, sessao, csrf, area):
    """Escolher para o ativo é do owner; criar ou editar o catálogo e o radar, do superusuário."""
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    h = apoio.entra(cliente, apoio.owner(sessao, a["id"]))
    _nao_cadastra_nem_decide_radar(cliente, h, t)
    assert _excecao(cliente, h, a, t).status_code == 201


def test_quem_so_le_ve_e_nao_escreve(cliente, sessao, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get("/api/tecnologias").status_code == 200
    assert cliente.get(f"/api/tecnologias/{t['id']}").status_code == 200
    assert _ligar(cliente, h, a, t).status_code == 403


def test_owner_de_outro_ativo_nao_liga(cliente, sessao, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    outro = apoio.registrar(cliente, csrf, area.id)
    h = apoio.entra(cliente, apoio.owner(sessao, outro["id"]))
    assert _ligar(cliente, h, a, t).status_code == 403
    assert _ligar(cliente, h, outro, t).status_code == 200


def test_sem_sessao_e_401(cliente):
    assert cliente.get("/api/tecnologias").status_code == 401


def test_excecao_de_quem_nao_e_owner_deste_ativo_e_403(cliente, sessao, csrf, area):
    t = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSADO)
    a = apoio.registrar(cliente, csrf, area.id)
    outro = apoio.registrar(cliente, csrf, area.id)
    _ligar(cliente, csrf, a, t)
    eid = _excecao(cliente, csrf, a, t).json()["tecnologias"][0]["excecao"]["id"]
    nova = _cadastrar(cliente, csrf)
    dono, alheio = apoio.owner(sessao, a["id"]), apoio.owner(sessao, outro["id"])
    h = apoio.entra(cliente, alheio)
    assert _excecao(cliente, h, a, nova).status_code == 403
    assert cliente.delete(f"/api/ativos/{a['id']}/excecoes/{eid}", headers=h).status_code == 403
    assert cliente.get(f"/api/ativos/{a['id']}").json()["permissoes"]["aceitar_excecao"] is False
    apoio.entra(cliente, dono)
    assert cliente.get(f"/api/ativos/{a['id']}").json()["permissoes"]["aceitar_excecao"] is True
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"/api/ativos/{a['id']}").json()["permissoes"]["aceitar_excecao"] is False


def test_a_definir_tambem_e_decisao_e_a_proposta_nao_volta(cliente, csrf):
    t = _radar(cliente, csrf, _cadastrar(cliente, csrf), None)
    assert t["radar"] is None
    assert t["radar_fonte"] == "Arquitetura, comitê de 10/11"
    assert t["radar_decidido_em"]
    r = cliente.patch(
        f"/api/tecnologias/{t['id']}",
        json={"versao_registro": t["versao_registro"], "fim_suporte_padrao": PASSADO},
        headers=csrf,
    )
    assert r.json()["radar"] is None


def test_ficha_traz_as_datas_da_tecnologia(cliente, csrf, area):
    t = _cadastrar(cliente, csrf, fim_suporte_estendido=None)
    a = apoio.registrar(cliente, csrf, area.id)
    item = _ligar(cliente, csrf, a, t).json()["tecnologias"][0]
    assert item["fim_suporte_padrao"] == LONGE
    assert item["fim_suporte_estendido"] is None


def test_excecao_antes_da_ligacao_aparece_na_ficha_e_pode_ser_encerrada(cliente, csrf, area):
    t = _radar(cliente, csrf, _cadastrar(cliente, csrf), "proibido")
    a = apoio.registrar(cliente, csrf, area.id)
    f = _excecao(cliente, csrf, a, t).json()
    assert f["tecnologias"] == []
    [e] = f["excecoes_sem_ligacao"]
    assert e["tecnologia_id"] == t["id"]
    assert e["tecnologia_nome"] == t["nome"]
    r = cliente.delete(f"/api/ativos/{a['id']}/excecoes/{e['id']}", headers=csrf)
    assert r.json()["excecoes_sem_ligacao"] == []


def test_ao_ligar_a_excecao_passa_para_a_linha_da_tecnologia(cliente, csrf, area):
    t = _cadastrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf, area.id)
    f = _excecao(cliente, csrf, a, t).json()
    assert len(f["excecoes_sem_ligacao"]) == 1
    ligada = _ligar(cliente, csrf, f, t).json()
    assert ligada["excecoes_sem_ligacao"] == []
    assert ligada["tecnologias"][0]["excecao"]
