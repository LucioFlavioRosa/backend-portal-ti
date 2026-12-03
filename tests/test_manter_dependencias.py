"""PUT e leitura de dependências, simulação pela API e ligações que nascem de resposta (D1, D2)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import AtivoAuditoria, Dependencia
from app.configuracao import obter_configuracao
from app.dominio.dependencias import SEM_DADOS, Ligacao, Marcas, conferir_ligacao, resumos
from app.dominio.erros import RegraViolada
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
BASICA = ["nao", "nao", "nao", "nao"]
INTERMEDIARIA = ["sim", "sim", "nao", "nao"]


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


def _ativo(cliente, csrf, area, **ajustes):
    return apoio.registrar(cliente, csrf, area.id, **ajustes)


def _salvar(cliente, csrf, ficha, **corpo):
    corpo.setdefault("versao", ficha["versao"])
    corpo.setdefault("ligacoes", [])
    return cliente.put(f"/api/ativos/{ficha['id']}/dependencias", json=corpo, headers=csrf)


def _dados(origem, destino, **extra):
    return {"tipo": "dados", "origem_id": origem, "destino_id": destino, **extra}


def _infra(origem, destino):
    return {"tipo": "infra", "origem_id": origem, "destino_id": destino}


def _pergunta(ficha, pid):
    return next(p for c in ficha["camadas"] for p in c["perguntas"] if p["id"] == pid)


def _impacto(cliente, ativo_id):
    r = cliente.get(f"/api/impacto/{ativo_id}")
    assert r.status_code == 200, r.text
    return r.json()


# -- regra pura -----------------------------------------------------------------


def test_resumo_de_quem_recebe_e_envia():
    r = resumos(
        [
            Ligacao("dados", "A", "recebe"),
            Ligacao("dados", "B", "envia", detalhada=True),
        ],
        [],
        Marcas(),
    )
    assert r["d1"] == "Recebe de: A · Envia para: B"
    assert r["d4"] == ""


def test_marca_de_que_nao_troca_dados_responde_d1_e_d4():
    r = resumos([], [], Marcas(sem_dados=True))
    assert r["d1"] == SEM_DADOS
    assert r["d4"]


def test_d4_so_com_todas_as_integracoes_detalhadas():
    r = resumos([Ligacao("dados", "A", "recebe", detalhada=True)], [], Marcas())
    assert r["d4"] == "1 de 1 integração detalhada"


def test_d3_mostra_o_grau():
    r = resumos(
        [Ligacao("para", "A", "derruba", grau="degrada")],
        [("Faturamento", "para")],
        Marcas(),
    )
    assert r["d3"] == "Sistemas: A (degrada) · Funções de negócio: Faturamento"


def test_quem_depende_de_mim_nao_responde_o_meu_d2():
    assert resumos([Ligacao("infra", "A", "derruba")], [], Marcas())["d2"] == ""


@pytest.mark.parametrize(
    "ajuste,frase",
    [
        ({"tipo": "x"}, "tipo"),
        ({"situacao": "x"}, "situação"),
        ({"fluxo": "x"}, "fluxo"),
        ({"grau": "para"}, "grau"),
        ({"destino": None}, "externo"),
        ({"destino_externo": "Fora"}, "externo"),
        ({"origem": "b", "destino": "b"}, "si mesmo"),
        ({"origem": "x", "destino": "y"}, "envolver"),
        ({"sentido_externo": "recebe"}, "sentido"),
    ],
)
def test_ligacao_invalida(ajuste, frase):
    base = {
        "tipo": "dados",
        "origem": "a",
        "destino": "b",
        "destino_externo": None,
        "grau": None,
        "fluxo": None,
        "situacao": "ativa",
        "sentido_externo": None,
    }
    with pytest.raises(RegraViolada, match=frase):
        conferir_ligacao("a", **{**base, **ajuste})


# -- a rota ---------------------------------------------------------------------


def test_salvar_aparece_nas_duas_pontas(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], b["id"], fluxo="logs", meio="API")])
    assert r.status_code == 200, r.text
    assert r.json()["dependencias"]["envia"][0]["destino_nome"] == b["nome"]
    assert r.json()["dependencias"]["envia"][0]["editavel"] is True

    outra = cliente.get(f"/api/ativos/{b['id']}").json()
    ligacao = outra["dependencias"]["recebe"][0]
    assert ligacao["origem_nome"] == a["nome"]
    assert ligacao["editavel"] is False
    assert ligacao["declarada_nome"] == a["nome"]
    assert _pergunta(outra, "d1")["resposta"] == f"Recebe de: {a['nome']}"


def test_ligacao_salva_conta_como_resposta_e_tira_a_pendencia(cliente, csrf, area):
    # A d2 é da Profunda desde o refinamento de campos (PR 2).
    a = _ativo(cliente, csrf, area, triagem=["sim", "sim", "sim", "nao"])
    b = _ativo(cliente, csrf, area)
    assert "d2" in {p["chave"] for p in a["pendencias"]}
    r = _salvar(cliente, csrf, a, ligacoes=[_infra(b["id"], a["id"])])
    assert "d2" not in {p["chave"] for p in r.json()["pendencias"]}
    assert r.json()["completude"] > a["completude"]


def test_d3_na_basica_entra_no_impacto_e_nao_vira_pendencia(cliente, csrf, area):
    a = _ativo(cliente, csrf, area, triagem=BASICA)
    b = _ativo(cliente, csrf, area)
    assert "d2" not in {p["chave"] for p in a["pendencias"]}
    assert _salvar(cliente, csrf, a, ligacoes=[_infra(b["id"], a["id"])]).status_code == 200
    assert [x["id"] for x in _impacto(cliente, b["id"])["param"]] == [a["id"]]


def test_salvar_de_novo_substitui_so_o_que_foi_declarado_aqui(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    c = _ativo(cliente, csrf, area)
    _salvar(cliente, csrf, b, ligacoes=[_dados(b["id"], a["id"])])
    r = _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], c["id"])])
    a2 = r.json()
    r = _salvar(cliente, csrf, a2, ligacoes=[])
    deps = r.json()["dependencias"]
    assert deps["envia"] == []
    assert [x["origem_id"] for x in deps["recebe"]] == [b["id"]]


def test_salvar_a_mesma_ligacao_atualiza_o_detalhe_sem_duplicar(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    a2 = _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], b["id"])]).json()
    r = _salvar(cliente, csrf, a2, ligacoes=[_dados(a["id"], b["id"], meio="SFTP")])
    assert r.json()["dependencias"]["envia"][0]["meio"] == "SFTP"
    total = sessao.scalar(
        select(func.count()).select_from(Dependencia).where(Dependencia.origem_id == a["id"])
    )
    assert total == 1


def test_ligacao_que_o_outro_lado_ja_declarou_nao_quebra_nem_duplica(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    _salvar(cliente, csrf, b, ligacoes=[_dados(a["id"], b["id"])])
    r = _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], b["id"])])
    assert r.status_code == 200, r.text
    assert len(r.json()["dependencias"]["envia"]) == 1
    assert r.json()["dependencias"]["envia"][0]["declarada_nome"] == b["nome"]


def test_externo_entra_com_o_sentido_e_nao_vira_ativo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _salvar(
        cliente,
        csrf,
        a,
        ligacoes=[
            {
                "tipo": "dados",
                "origem_id": a["id"],
                "destino_externo": "Sistema da Prefeitura",
                "sentido_externo": "recebe",
            }
        ],
    )
    assert r.status_code == 200, r.text
    ficha = r.json()
    assert ficha["dependencias"]["externos"][0]["destino_externo"] == "Sistema da Prefeitura"
    assert _pergunta(ficha, "d1")["resposta"] == "Recebe de: Sistema da Prefeitura"


def test_marcar_que_nao_troca_dados_responde_e_desmarcar_volta(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, sem_dados=True)
    ficha = r.json()
    assert ficha["dependencias"]["sem_dados"] is True
    assert _pergunta(ficha, "d1")["resposta"] == SEM_DADOS
    r = _salvar(cliente, csrf, ficha, sem_dados=False)
    assert r.json()["dependencias"]["sem_dados"] is False
    assert _pergunta(r.json(), "d1")["resposta"] is None


def test_marcar_que_nao_troca_dados_tendo_integracao_e_422(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, sem_dados=True, ligacoes=[_dados(a["id"], b["id"])])
    assert r.status_code == 422


def test_nao_sei_em_dependencia_grava_e_conta(cliente, csrf, area):
    a = _ativo(cliente, csrf, area, triagem=INTERMEDIARIA)
    r = cliente.put(
        f"/api/ativos/{a['id']}/respostas/d2", json={"nao_sei": True, "versao": 0}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert _pergunta(r.json(), "d2")["nao_sei"] is True
    assert "d2" not in {p["chave"] for p in r.json()["pendencias"]}


def test_funcoes_declaradas_entram_na_simulacao(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    # Uma função que o próprio ativo não sustenta: a dele (P001) cairia junto e viraria "para".
    funcao = next(f for f in cliente.get("/api/funcoes").json() if f["id"] != "P001")
    r = _salvar(cliente, csrf, a, funcoes_afetadas=[{"funcao_id": funcao["id"], "grau": "degrada"}])
    assert r.status_code == 200, r.text
    assert r.json()["dependencias"]["funcoes_afetadas"][0]["funcao_id"] == funcao["id"]
    f = next(x for x in _impacto(cliente, a["id"])["funcoes"] if x["id"] == funcao["id"])
    assert (f["id"], f["nome"], f["estado"], f["declarada"]) == (
        funcao["id"],
        funcao["nome"],
        "degrada",
        True,
    )
    assert f["bloco"] == funcao["bloco"]


def test_funcao_inexistente_e_422(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, funcoes_afetadas=[{"funcao_id": "x", "grau": "para"}])
    assert r.status_code == 422


def test_ativo_inexistente_na_ligacao_e_422(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    outro = "00000000-0000-4000-8000-000000000000"
    assert _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], outro)]).status_code == 422


def test_ligacao_repetida_no_corpo_e_422(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    d = _dados(a["id"], b["id"])
    assert _salvar(cliente, csrf, a, ligacoes=[d, d]).status_code == 422


def test_versao_desatualizada_e_409_e_nao_grava(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, versao=99, ligacoes=[_dados(a["id"], b["id"])])
    assert r.status_code == 409
    assert cliente.get(f"/api/ativos/{a['id']}").json()["dependencias"]["envia"] == []


def test_a_trilha_registra_em_palavras(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    a2 = _salvar(cliente, csrf, a, ligacoes=[_infra(b["id"], a["id"])]).json()
    _salvar(cliente, csrf, a2, ligacoes=[])
    linhas = list(
        sessao.scalars(
            select(AtivoAuditoria)
            .where(AtivoAuditoria.ativo_id == a["id"], AtivoAuditoria.tabela == "dependencia")
            .order_by(AtivoAuditoria.id)
        )
    )
    assert [x.campo for x in linhas] == ["infra", "infra"]
    assert linhas[0].valor_anterior is None
    assert linhas[0].valor_novo
    assert linhas[1].valor_novo is None


def test_quem_so_le_ve_e_nao_salva(cliente, sessao, csrf, area):
    a = _ativo(cliente, csrf, area)
    leitura = apoio.entra_com_papel(cliente, sessao, "leitura")
    assert _salvar(cliente, leitura, a).status_code == 403
    assert cliente.get(f"/api/ativos/{a['id']}/dependencias").status_code == 200
    assert cliente.get("/api/dependencias").status_code == 200
    assert cliente.get(f"/api/impacto/{a['id']}").status_code == 200


def test_sem_sessao_e_401(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    cliente.cookies.clear()
    assert cliente.get(f"/api/impacto/{a['id']}").status_code == 401
    assert cliente.get("/api/dependencias").status_code == 401


def test_gestor_fora_da_torre_nao_salva(cliente, sessao, csrf, area):
    t = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    gestor = apoio.entra_com_papel(cliente, sessao, "gestor_torre", irrestrito=False)
    assert _salvar(cliente, gestor, a).status_code == 403


# -- simulação pela API ----------------------------------------------------------


def test_simulacao_com_nomes_caminho_e_cobertura(cliente, csrf, area):
    provedor = _ativo(cliente, csrf, area)
    robo = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, robo, ligacoes=[_infra(provedor["id"], robo["id"])])
    assert r.status_code == 200, r.text
    s = _impacto(cliente, provedor["id"])
    assert s["nome"] == provedor["nome"]
    afetado = s["param"][0]
    assert (afetado["id"], afetado["nome"], afetado["nivel"]) == (robo["id"], robo["nome"], 1)
    via = afetado["via"][0]
    assert via["origem_nome"] == provedor["nome"]
    assert via["declarada_nome"] == robo["nome"]
    assert s["cobertura"]["informam_infra"] >= 1
    assert s["cobertura"]["fichas"] >= 2


def test_simulacao_de_ativo_inexistente_e_404(cliente, csrf):
    assert cliente.get("/api/impacto/00000000-0000-4000-8000-000000000000").status_code == 404


def test_simulacao_com_ciclo_pela_api(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    a2 = _salvar(cliente, csrf, a, ligacoes=[_infra(a["id"], b["id"])]).json()
    assert _salvar(cliente, csrf, b, ligacoes=[_infra(b["id"], a["id"])]).status_code == 200
    assert a2
    assert [x["id"] for x in _impacto(cliente, a["id"])["param"]] == [b["id"]]


def test_funcao_do_ativo_entra_na_simulacao_e_desativado_nao_conta(cliente, csrf, area):
    funcao = cliente.get("/api/funcoes").json()[0]["id"]
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    corpo = {"funcoes": [funcao], "funcoes_confirmadas": True}
    assert (
        cliente.put(
            f"/api/ativos/{a['id']}/funcoes",
            json={"versao": a["versao"], **corpo},
            headers=csrf,
        ).status_code
        == 200
    )
    b2 = cliente.put(
        f"/api/ativos/{b['id']}/funcoes", json={"versao": b["versao"], **corpo}, headers=csrf
    ).json()
    f = _impacto(cliente, a["id"])["funcoes"][0]
    assert (f["estado"], f["total"]) == ("parcial", 2)
    r = cliente.post(
        f"/api/ativos/{b['id']}/desativacao", json={"versao": b2["versao"]}, headers=csrf
    )
    assert r.status_code == 200, r.text
    f = _impacto(cliente, a["id"])["funcoes"][0]
    assert (f["estado"], f["total"]) == ("para", 1)


def test_lista_de_todas_as_ligacoes(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], b["id"])])
    r = cliente.get("/api/dependencias")
    assert any(x["origem_id"] == a["id"] and x["destino_id"] == b["id"] for x in r.json())


# -- D1, D2: ligações que nascem de resposta ---------------------------------------


AUTOMACAO = {"campo": "nao", "dentro": "nao", "uso": "a", "quem": "ti"}


def _provedor(cliente, csrf, area, nome):
    return _ativo(cliente, csrf, area, nome=nome, instancia_propria=True)


def _responder(cliente, csrf, ativo_id, pergunta, valor, versao=0):
    r = cliente.put(
        f"/api/ativos/{ativo_id}/respostas/{pergunta}",
        json={"valor": valor, "versao": versao},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_d1_power_automate_liga_o_robo_a_power_platform_e_o_impacto_mostra(cliente, csrf, area):
    pp = _provedor(cliente, csrf, area, "Microsoft Power Platform")
    robo = _ativo(cliente, csrf, area, respostas_do_registro=AUTOMACAO)
    ficha = _responder(cliente, csrf, robo["id"], "a3", "Power Automate")
    ligacao = ficha["dependencias"]["depende_de"][0]
    assert ligacao["origem_id"] == pp["id"]
    assert ligacao["observacao"] == "ferramenta"
    assert ligacao["fonte"] == "resposta:a3"
    assert ligacao["editavel"] is False
    assert [x["id"] for x in _impacto(cliente, pp["id"])["param"]] == [robo["id"]]


def test_d2_trocar_a_ferramenta_desfaz_a_ligacao(cliente, csrf, area):
    pp = _provedor(cliente, csrf, area, "Microsoft Power Platform")
    robo = _ativo(cliente, csrf, area, respostas_do_registro=AUTOMACAO)
    _responder(cliente, csrf, robo["id"], "a3", "Power Automate")
    ficha = _responder(cliente, csrf, robo["id"], "a3", "UiPath", versao=1)
    assert ficha["dependencias"]["depende_de"] == []
    assert _impacto(cliente, pp["id"])["param"] == []


def test_login_pelo_entra_liga_ao_provedor_com_a_observacao(cliente, csrf, area):
    entra = _provedor(cliente, csrf, area, "Microsoft EntraID")
    a = _ativo(cliente, csrf, area)
    ficha = _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    assert ficha["dependencias"]["depende_de"][0]["origem_id"] == entra["id"]
    assert ficha["dependencias"]["depende_de"][0]["observacao"] == "login (Camada 5)"


def test_trocar_de_provedor_troca_a_ligacao(cliente, csrf, area):
    _provedor(cliente, csrf, area, "Microsoft EntraID")
    ad = _provedor(cliente, csrf, area, "Active Directory")
    a = _ativo(cliente, csrf, area)
    _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    ficha = _responder(cliente, csrf, a["id"], "s4", "Active Directory (LDAP / Kerberos)", versao=1)
    assert [x["origem_id"] for x in ficha["dependencias"]["depende_de"]] == [ad["id"]]


def test_sem_o_provedor_cadastrado_a_resposta_grava_e_nao_liga(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    ficha = _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    assert _pergunta(ficha, "s4")["resposta"] == "SSO pelo Microsoft Entra ID"
    assert ficha["dependencias"]["depende_de"] == []


def test_o_codigo_do_provedor_casa_sem_hifen_nem_pontuacao():
    from app.dominio.dependencias import codigo_compacto

    assert codigo_compacto("microsoft-entra-id") == codigo_compacto("microsoft-entraid")
    assert codigo_compacto("Active-Directory") == "activedirectory"
    assert codigo_compacto("microsoft-entra-id-2") != codigo_compacto("microsoft-entraid")


def test_o_provedor_com_o_nome_oficial_tambem_liga(cliente, csrf, area):
    """P16: "Microsoft Entra ID" vira `microsoft-entra-id`, e o mapa diz `microsoft-entraid`."""
    entra = _provedor(cliente, csrf, area, "Microsoft Entra ID")
    a = _ativo(cliente, csrf, area)
    ficha = _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    assert [x["origem_id"] for x in ficha["dependencias"]["depende_de"]] == [entra["id"]]


def test_provedor_cadastrado_depois_liga_quem_ja_tinha_respondido(cliente, csrf, area):
    """T8: a resposta veio antes do provedor; a ligação nasce quando ele é registrado."""
    a = _ativo(cliente, csrf, area)
    robo = _ativo(cliente, csrf, area, respostas_do_registro=AUTOMACAO)
    _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    _responder(cliente, csrf, robo["id"], "a3", "Power Automate")

    entra = _provedor(cliente, csrf, area, "Microsoft Entra ID")
    pp = _provedor(cliente, csrf, area, "Microsoft Power Platform")

    def provedores(id_):
        ficha = cliente.get(f"/api/ativos/{id_}").json()
        return [(x["origem_id"], x["fonte"]) for x in ficha["dependencias"]["depende_de"]]

    assert provedores(a["id"]) == [(entra["id"], "resposta:s4")]
    assert provedores(robo["id"]) == [(pp["id"], "resposta:a3")]
    # Nasceu da resposta: some quando ela muda, como a que nasce ao responder.
    _responder(cliente, csrf, a["id"], "s4", "Active Directory (LDAP / Kerberos)", versao=1)
    assert provedores(a["id"]) == []


def test_provedor_desativado_nao_recebe_ligacao_nova(cliente, csrf, area):
    entra = _provedor(cliente, csrf, area, "Microsoft Entra ID")
    r = cliente.post(
        f"/api/ativos/{entra['id']}/desativacao", json={"versao": entra["versao"]}, headers=csrf
    )
    assert r.status_code == 200, r.text
    a = _ativo(cliente, csrf, area)
    ficha = _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    assert ficha["dependencias"]["depende_de"] == []


def test_dois_provedores_com_o_mesmo_codigo_compacto_nao_ligam_a_nenhum(cliente, csrf, area):
    """Ambíguo: escolher um em silêncio poderia ligar ao sistema errado."""
    _provedor(cliente, csrf, area, "Microsoft Entra ID")
    _provedor(cliente, csrf, area, "Microsoft EntraID")
    a = _ativo(cliente, csrf, area)
    ficha = _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    assert ficha["dependencias"]["depende_de"] == []


def test_o_segundo_provedor_ambiguo_nao_herda_as_respostas_anteriores(cliente, csrf, area):
    primeiro = _provedor(cliente, csrf, area, "Microsoft Entra ID")
    a = _ativo(cliente, csrf, area)
    _responder(cliente, csrf, a["id"], "s4", "SSO pelo Microsoft Entra ID")
    _provedor(cliente, csrf, area, "Microsoft EntraID")
    ficha = cliente.get(f"/api/ativos/{a['id']}").json()
    assert [x["origem_id"] for x in ficha["dependencias"]["depende_de"]] == [primeiro["id"]]


def test_salvar_as_dependencias_nao_toca_na_que_nasceu_de_resposta(cliente, csrf, area):
    pp = _provedor(cliente, csrf, area, "Microsoft Power Platform")
    robo = _ativo(cliente, csrf, area, respostas_do_registro=AUTOMACAO)
    ficha = _responder(cliente, csrf, robo["id"], "a3", "Power Automate")
    r = _salvar(cliente, csrf, ficha, ligacoes=[])
    assert [x["origem_id"] for x in r.json()["dependencias"]["depende_de"]] == [pp["id"]]


def test_a_ligacao_manual_igual_nao_quebra_e_nao_some_com_a_resposta(cliente, csrf, area):
    pp = _provedor(cliente, csrf, area, "Microsoft Power Platform")
    robo = _ativo(cliente, csrf, area, respostas_do_registro=AUTOMACAO)
    assert _salvar(cliente, csrf, robo, ligacoes=[_infra(pp["id"], robo["id"])]).status_code == 200
    ficha = _responder(cliente, csrf, robo["id"], "a3", "Power Automate")
    assert ficha["dependencias"]["depende_de"][0]["fonte"] == "ficha:d2"
    ficha = _responder(cliente, csrf, robo["id"], "a3", "UiPath", versao=1)
    assert [x["origem_id"] for x in ficha["dependencias"]["depende_de"]] == [pp["id"]]


def test_mapa_de_provedores_e_tabela(sessao):
    from app.banco.tabelas_ativos import ProvedorPorResposta

    linhas = sessao.scalars(select(ProvedorPorResposta))
    pares = {(p.pergunta_id, p.provedor_codigo) for p in linhas}
    assert pares == {
        ("a3", "microsoft-power-platform"),
        ("s4", "microsoft-entraid"),
        ("s4", "active-directory"),
    }


def test_quem_e_provedor_de_outro_pode_marcar_que_nao_depende_de_ninguem(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, sem_infra=True, ligacoes=[_infra(a["id"], b["id"])])
    assert r.status_code == 200, r.text
    assert r.json()["dependencias"]["sem_infra"] is True


def test_quem_depende_nao_pode_marcar_que_nao_depende(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, a, sem_infra=True, ligacoes=[_infra(b["id"], a["id"])])
    assert r.status_code == 422


def test_quem_depende_de_externo_nao_pode_marcar_que_nao_depende(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    externo = {"tipo": "infra", "origem_id": a["id"], "destino_externo": "Nuvem"}
    assert _salvar(cliente, csrf, a, sem_infra=True, ligacoes=[externo]).status_code == 422


def test_corrida_entre_as_duas_pontas_e_409_e_nao_500(cliente, csrf, area, sessao, monkeypatch):
    """Cada ponta trava a sua ficha: as duas passam pela conferência e o índice decide."""
    from app.banco import gravar
    from app.casos_de_uso import manter_dependencias as caso

    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)

    def outra_ponta_chegou_antes(s, registro, *, ao_colidir):
        s.add(
            Dependencia(
                origem_id=a["id"],
                destino_id=b["id"],
                tipo="dados",
                fonte="ficha:d1",
                declarada_no_ativo=b["id"],
                situacao="ativa",
            )
        )
        s.flush()
        return gravar.inserir(s, registro, ao_colidir=ao_colidir)

    monkeypatch.setattr(caso, "inserir", outra_ponta_chegou_antes)
    r = _salvar(cliente, csrf, a, ligacoes=[_dados(a["id"], b["id"])])
    assert r.status_code == 409, r.text
    assert "Recarregue" in r.json()["detalhe"]


def test_resposta_calculada_nao_finge_ser_declarada(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    b2 = _salvar(cliente, csrf, b, sem_infra=True).json()
    assert _pergunta(b2, "d2")["origem"] == "declarada"
    _salvar(cliente, csrf, a, ligacoes=[_infra(a["id"], b["id"])])
    agora = cliente.get(f"/api/ativos/{b['id']}").json()
    assert _pergunta(agora, "d2")["resposta"] == a["nome"]
    assert _pergunta(agora, "d2")["origem"] is None
    assert agora["dependencias"]["sem_infra"] is False
