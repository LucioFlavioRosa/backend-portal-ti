"""PUT e leitura de dependências, simulação pela API e ligações que nascem de resposta (D1, D2)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import AtivoAuditoria, AtivoImpactoFuncao, Dependencia, Resposta
from app.configuracao import obter_configuracao
from app.dominio.dependencias import (
    SEM_DADOS,
    Ligacao,
    Marcas,
    conferir_ligacao,
    resumos,
    tipos_substituidos,
)
from app.dominio.erros import RegraViolada
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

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


def _infra_da_varredura(sessao, origem, destino):
    """Infraestrutura confirmada da varredura: uma das ligações que o Impacto conta."""
    sessao.add(
        Dependencia(
            origem_id=origem["id"],
            destino_id=destino["id"],
            tipo="infra",
            situacao="ativa",
            fonte="varredura:databricks",
            declarada_no_ativo=destino["id"],
        )
    )
    sessao.flush()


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
    ligacao = _dados(a["id"], b["id"], fluxo="logs", meio="API / webservice")
    r = _salvar(cliente, csrf, a, ligacoes=[ligacao])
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
    # A d1 é obrigatória do registro, em qualquer profundidade.
    a = _ativo(cliente, csrf, area, triagem=["sim", "sim", "sim", "nao"])
    b = _ativo(cliente, csrf, area)
    assert "d1" in {p["chave"] for p in a["pendencias"]}
    ligacao = _dados(a["id"], b["id"], fluxo="logs", meio="API / webservice")
    r = _salvar(cliente, csrf, a, ligacoes=[ligacao])
    assert "d1" not in {p["chave"] for p in r.json()["pendencias"]}
    assert r.json()["completude"] > a["completude"]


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
    arquivo = "Arquivo automático (SFTP, pasta, CSV)"
    r = _salvar(cliente, csrf, a2, ligacoes=[_dados(a["id"], b["id"], meio=arquivo)])
    assert r.json()["dependencias"]["envia"][0]["meio"] == arquivo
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


def test_funcoes_declaradas_ficam_gravadas_mas_fora_da_simulacao(cliente, csrf, area):
    """A seção d3 saiu com a 0042: o que foi declarado fica, e o Impacto não o usa."""
    a = _ativo(cliente, csrf, area)
    # Uma função que o próprio ativo não sustenta: a dele (P001) cairia junto e viraria "para".
    funcao = next(f for f in cliente.get("/api/funcoes").json() if f["id"] != "P001")
    r = _salvar(cliente, csrf, a, funcoes_afetadas=[{"funcao_id": funcao["id"], "grau": "degrada"}])
    assert r.status_code == 200, r.text
    assert r.json()["dependencias"]["funcoes_afetadas"][0]["funcao_id"] == funcao["id"]
    assert funcao["id"] not in {x["id"] for x in _impacto(cliente, a["id"])["funcoes"]}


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
    leitura = apoio.entra_com_papel(cliente, sessao, "comum")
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
    gestor = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    assert _salvar(cliente, gestor, a).status_code == 403


# -- simulação pela API ----------------------------------------------------------


def test_simulacao_com_nomes_caminho_e_cobertura(cliente, csrf, area, sessao):
    provedor = _ativo(cliente, csrf, area)
    robo = _ativo(cliente, csrf, area)
    _infra_da_varredura(sessao, provedor, robo)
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


def test_simulacao_com_ciclo_pela_api(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    _infra_da_varredura(sessao, a, b)
    _infra_da_varredura(sessao, b, a)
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

# -- substituir só os dados no PUT (RF-2) ----------------------------------------------

RECUSA_SO_DADOS = "Com substituir dados, mande só as ligações de dados e a marca sem_dados"


@pytest.mark.parametrize(
    ("campos", "tipos"),
    [
        ({"ligacoes"}, ["infra"]),
        ({"ligacoes"}, ["dados", "para"]),
        ({"funcoes_afetadas"}, []),
        ({"sem_infra"}, []),
        ({"sem_impacto"}, []),
    ],
)
def test_ca249_substituir_dados_recusa_o_que_nao_e_dado(campos, tipos):
    with pytest.raises(RegraViolada, match=RECUSA_SO_DADOS):
        tipos_substituidos("dados", campos, tipos)


def test_ca249_substituir_dados_troca_so_os_dados():
    campos = {"versao", "substituir", "ligacoes", "sem_dados"}
    assert tipos_substituidos("dados", campos, ["dados", "dados"]) == {"dados"}


def test_ca249_substituir_tudo_troca_os_tres_tipos():
    campos = {"ligacoes", "funcoes_afetadas", "sem_dados", "sem_infra", "sem_impacto"}
    assert tipos_substituidos("tudo", campos, ["dados", "infra", "para"]) == {
        "dados",
        "infra",
        "para",
    }


def test_ca249_valor_desconhecido_e_recusado():
    with pytest.raises(RegraViolada, match="Mande substituir tudo ou dados."):
        tipos_substituidos("infra", set(), [])


def _ficha_antiga(cliente, csrf, area, *, marcas: bool):
    """Ativo com o que a ficha declarava antes da RF-1: infra, para, funções e as duas marcas."""
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    c = _ativo(cliente, csrf, area)
    funcao = next(f for f in cliente.get("/api/funcoes").json() if f["id"] != "P001")
    corpo = (
        {"sem_infra": True, "sem_impacto": True}
        if marcas
        else {
            "ligacoes": [
                {**_infra(b["id"], a["id"]), "observacao": "Rede da unidade"},
                {"tipo": "para", "origem_id": a["id"], "destino_id": c["id"], "grau": "degrada"},
                _dados(a["id"], c["id"]),
            ],
            "funcoes_afetadas": [{"funcao_id": funcao["id"], "grau": "degrada"}],
        }
    )
    r = _salvar(cliente, csrf, a, **corpo)
    assert r.status_code == 200, r.text
    return r.json(), b


def _no_banco(sessao, ativo_id) -> dict:
    """O que a ficha declara, lido do banco: ligações por tipo, funções e as respostas d1 a d3."""
    sessao.expire_all()
    ligacoes = sorted(
        (
            d.tipo,
            str(d.origem_id),
            str(d.destino_id),
            d.grau,
            d.fonte,
            d.fluxo,
            d.meio,
            d.situacao,
            d.observacao,
        )
        for d in sessao.scalars(
            select(Dependencia).where(Dependencia.declarada_no_ativo == ativo_id)
        )
    )
    funcoes = sorted(
        (f.funcao_id, f.grau)
        for f in sessao.scalars(
            select(AtivoImpactoFuncao).where(AtivoImpactoFuncao.ativo_id == ativo_id)
        )
    )
    linhas = {p: sessao.get(Resposta, (ativo_id, p)) for p in ("d1", "d2", "d3")}
    respostas = {
        p: (r.valor, r.origem, r.nao_sei, r.versao) if r else None for p, r in linhas.items()
    }
    return {"ligacoes": ligacoes, "funcoes": funcoes, "respostas": respostas}


def _sem_dados(estado: dict) -> dict:
    return {**estado, "ligacoes": [x for x in estado["ligacoes"] if x[0] != "dados"]}


@pytest.mark.parametrize("marcas", [False, True], ids=["ligacoes-e-funcoes", "marcas"])
def test_ca247_substituir_dados_troca_os_dados_e_nao_perde_o_resto(
    cliente, csrf, area, sessao, marcas
):
    # As marcas e as ligações não convivem (marcar "não depende de infraestrutura" com uma infra
    # é 422): por isso dois casos, um com as ligações e as funções, outro com as marcas.
    a, b = _ficha_antiga(cliente, csrf, area, marcas=marcas)
    antes = _no_banco(sessao, a["id"])

    r = _salvar(cliente, csrf, a, substituir="dados", ligacoes=[_dados(b["id"], a["id"])])
    assert r.status_code == 200, r.text

    depois = _no_banco(sessao, a["id"])
    assert _sem_dados(depois) | {"respostas": None} == _sem_dados(antes) | {"respostas": None}
    assert {k: depois["respostas"][k] for k in ("d2", "d3")} == {
        k: antes["respostas"][k] for k in ("d2", "d3")
    }
    assert [x[:5] for x in depois["ligacoes"] if x[0] == "dados"] == [
        ("dados", b["id"], a["id"], None, "ficha:d1")
    ]


def test_ca247_substituir_dados_grava_a_marca_sem_dados(cliente, csrf, area, sessao):
    a, _ = _ficha_antiga(cliente, csrf, area, marcas=True)
    r = _salvar(cliente, csrf, a, substituir="dados", sem_dados=True)
    assert r.status_code == 200, r.text
    estado = _no_banco(sessao, a["id"])
    assert estado["respostas"]["d1"][0] == SEM_DADOS
    assert estado["respostas"]["d2"] and estado["respostas"]["d3"]


@pytest.mark.parametrize(
    "extra",
    [
        {"funcoes_afetadas": []},
        {"sem_infra": False},
        {"sem_impacto": True},
    ],
)
def test_ca247_substituir_dados_com_campo_do_resto_e_422(cliente, csrf, area, sessao, extra):
    a, _ = _ficha_antiga(cliente, csrf, area, marcas=False)
    antes = _no_banco(sessao, a["id"])
    r = _salvar(cliente, csrf, a, substituir="dados", **extra)
    assert r.status_code == 422
    assert RECUSA_SO_DADOS in r.text
    assert _no_banco(sessao, a["id"]) == antes


@pytest.mark.parametrize("tipo", ["infra", "para"])
def test_ca247_substituir_dados_com_ligacao_que_nao_e_dado_e_422(cliente, csrf, area, tipo):
    a, b = _ficha_antiga(cliente, csrf, area, marcas=True)
    ligacao = {"tipo": tipo, "origem_id": b["id"], "destino_id": a["id"]}
    r = _salvar(cliente, csrf, a, substituir="dados", ligacoes=[ligacao])
    assert r.status_code == 422
    assert RECUSA_SO_DADOS in r.text


def test_ca249_valor_desconhecido_pela_rota_e_422(cliente, csrf, area, sessao):
    a, b = _ficha_antiga(cliente, csrf, area, marcas=True)
    antes = _no_banco(sessao, a["id"])
    r = _salvar(cliente, csrf, a, substituir="infra", ligacoes=[_dados(b["id"], a["id"])])
    assert r.status_code == 422
    assert "substituir" in r.text
    assert _no_banco(sessao, a["id"]) == antes


@pytest.mark.parametrize("substituir", [None, "tudo"])
def test_ca248_sem_o_campo_ou_tudo_substitui_tudo_como_antes(
    cliente, csrf, area, sessao, substituir
):
    a, b = _ficha_antiga(cliente, csrf, area, marcas=False)
    corpo = {"ligacoes": [_dados(b["id"], a["id"])]}
    if substituir:
        corpo["substituir"] = substituir
    r = _salvar(cliente, csrf, a, **corpo)
    assert r.status_code == 200, r.text
    estado = _no_banco(sessao, a["id"])
    assert [x[:5] for x in estado["ligacoes"]] == [("dados", b["id"], a["id"], None, "ficha:d1")]
    assert estado["funcoes"] == []


def test_ca250_superusuario_e_owner_gravam_so_os_dados(cliente, csrf, area, sessao):
    a, b = _ficha_antiga(cliente, csrf, area, marcas=True)
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=u)
    a = _salvar(cliente, csrf, a, substituir="dados").json()
    a = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "owner_id": str(pessoa.id)},
        headers=csrf,
    ).json()
    limpar_todos()
    dono = apoio.entra(cliente, u)
    r = _salvar(cliente, dono, a, substituir="dados", ligacoes=[_dados(b["id"], a["id"])])
    assert r.status_code == 200, r.text


def test_ca250_quem_so_le_e_quem_esta_fora_nao_gravam_os_dados(cliente, csrf, area, sessao):
    t = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    leitura = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _salvar(cliente, leitura, a, substituir="dados").status_code == 403
    alheio = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    assert _salvar(cliente, alheio, a, substituir="dados").status_code == 403


def test_ca250_versao_desatualizada_com_substituir_dados_e_409(cliente, csrf, area, sessao):
    a, b = _ficha_antiga(cliente, csrf, area, marcas=True)
    antes = _no_banco(sessao, a["id"])
    r = _salvar(cliente, csrf, a, versao=1, substituir="dados", ligacoes=[_dados(b["id"], a["id"])])
    assert r.status_code == 409
    assert _no_banco(sessao, a["id"]) == antes


def test_put_das_dependencias_omitido_mantem_e_nulo_explicito_volta_ao_padrao(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    ligacao = _dados(
        a["id"], b["id"], fluxo="logs", meio="Manual", frequencia="Semanal", mantido_por="AMS"
    )
    r = _salvar(cliente, csrf, a, ligacoes=[ligacao])
    assert r.status_code == 200, r.text

    def estado():
        sessao.expire_all()
        d = sessao.scalar(select(Dependencia).where(Dependencia.origem_id == a["id"]))
        return d.fluxo, d.meio, d.frequencia, d.mantido_por

    r = _salvar(cliente, csrf, r.json(), ligacoes=[_dados(a["id"], b["id"])])
    assert r.status_code == 200, r.text
    assert estado() == ("logs", "Manual", "Semanal", "AMS")

    nulos = _dados(a["id"], b["id"], fluxo=None, meio=None, frequencia=None, mantido_por=None)
    r = _salvar(cliente, csrf, r.json(), ligacoes=[nulos])
    assert r.status_code == 200, r.text
    assert estado() == ("negocio", None, None, None)


# -- a Propagação mostra todas as ligações, só para leitura (CA-370 a CA-374) ----------------

_NUMEROS = ("param", "degradam", "possiveis", "funcoes", "cobertura")


def _ligar(sessao, origem, destino=None, **campos):
    """Grava uma ligação direto no banco; `declarada` é o ativo que a declara (padrão: a origem)."""
    declarada = campos.pop("declarada", origem)
    campos.setdefault("situacao", "ativa")
    campos.setdefault("fonte", "varredura:databricks")
    if campos.get("a_confirmar"):
        campos.update(varredura_em=date.today(), varredura_evidencia="x")
    sessao.add(
        Dependencia(
            origem_id=origem["id"],
            destino_id=destino["id"] if destino else None,
            declarada_no_ativo=declarada["id"],
            **campos,
        )
    )
    sessao.flush()


def _por_nome(itens):
    return {x["nome"]: x for x in itens}


def test_ca370_a_propagacao_lista_de_quem_o_ativo_depende(cliente, csrf, area, sessao):
    a, provedor, origem_dados, nuvem = (_ativo(cliente, csrf, area) for _ in range(4))
    _ligar(sessao, provedor, a, tipo="infra", declarada=a)
    _ligar(sessao, nuvem, a, tipo="para", grau="degrada", fonte="ficha:d3", declarada=a)
    _ligar(
        sessao, origem_dados, a, tipo="dados", fluxo="logs", dados="Pedidos", fonte="ficha:d1",
        declarada=a,
    )
    itens = _por_nome(_impacto(cliente, a["id"])["depende_de"])
    assert set(itens) == {provedor["nome"], nuvem["nome"], origem_dados["nome"]}
    infra = itens[provedor["nome"]]
    assert (infra["id"], infra["sentido"], infra["tipo"], infra["dados"]) == (
        provedor["id"], "entra", "infra", False,
    )
    assert infra["fora_do_inventario"] is False and infra["a_confirmar"] is False
    assert itens[nuvem["nome"]]["grau"] == "degrada"
    dado = itens[origem_dados["nome"]]
    assert (dado["dados"], dado["fluxo"], dado["descricao_dados"]) == (True, "logs", "Pedidos")


def test_ca371_ligacao_fora_do_inventario_vai_em_externos(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    _ligar(sessao, a, tipo="infra", destino_externo="Servidor do fornecedor", fonte="ficha:d2")
    _ligar(
        sessao, a, tipo="dados", destino_externo="Banco Central", sentido_externo="envia",
        dados="Remessa", fonte="ficha:d1",
    )
    _ligar(
        sessao, a, tipo="dados", destino_externo="Receita", sentido_externo="recebe",
        a_confirmar=True,
    )
    s = _impacto(cliente, a["id"])
    externos = _por_nome(s["externos"])
    assert set(externos) == {"Servidor do fornecedor", "Banco Central", "Receita"}
    assert all(x["id"] is None and x["fora_do_inventario"] for x in externos.values())
    assert externos["Servidor do fornecedor"]["sentido"] == "entra"
    assert externos["Banco Central"]["sentido"] == "sai"
    assert externos["Banco Central"]["descricao_dados"] == "Remessa"
    assert externos["Receita"]["sentido"] == "entra"
    assert externos["Receita"]["a_confirmar"] is True
    assert s["depende_de"] == []


def test_ca372_a_propagacao_espelha_o_mapa_de_dependencias_da_ficha(cliente, csrf, area, sessao):
    a, p, q = (_ativo(cliente, csrf, area) for _ in range(3))
    _ligar(sessao, p, a, tipo="infra", fonte="ficha:d2", declarada=a)
    _ligar(sessao, q, a, tipo="dados", fonte="ficha:d1", declarada=a)
    _ligar(sessao, a, tipo="infra", destino_externo="Nuvem X", fonte="ficha:d2")
    mapa = cliente.get(f"/api/ativos/{a['id']}/dependencias").json()
    s = _impacto(cliente, a["id"])

    def chaves(itens):
        return sorted(x["origem_id"] for x in itens)

    assert sorted(x["id"] for x in s["depende_de"]) == chaves(mapa["depende_de"] + mapa["recebe"])
    assert sorted(x["nome"] for x in s["externos"]) == sorted(
        x["destino_externo"] for x in mapa["externos"]
    )
    assert {x["id"] for x in s["depende_de"]} == {p["id"], q["id"]}


def test_ca373_os_numeros_do_impacto_nao_mudam_com_as_ligacoes_a_mais(
    cliente, csrf, area, sessao
):
    a, jusante, p, q, r = (_ativo(cliente, csrf, area) for _ in range(5))
    _ligar(sessao, a, jusante, tipo="infra", declarada=jusante)
    antes = _impacto(cliente, a["id"])
    assert antes["param"] and antes["depende_de"] == [] and antes["externos"] == []

    _ligar(sessao, p, a, tipo="infra", fonte="ficha:d2", declarada=a)
    _ligar(sessao, q, a, tipo="dados", fonte="ficha:d1", declarada=a)
    _ligar(sessao, r, a, tipo="infra", a_confirmar=True, declarada=a)
    _ligar(sessao, a, tipo="infra", destino_externo="Nuvem X", fonte="ficha:d2")
    _ligar(
        sessao, a, tipo="dados", destino_externo="Banco", sentido_externo="envia", fonte="ficha:d1"
    )
    depois = _impacto(cliente, a["id"])

    assert len(depois["depende_de"]) == 3 and len(depois["externos"]) == 2
    assert {k: depois[k] for k in _NUMEROS} == {k: antes[k] for k in _NUMEROS}


def test_ca374_quem_le_o_inventario_ve_as_ligacoes_como_ve_o_mapa_da_ficha(
    cliente, csrf, area, sessao
):
    a, p = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    _ligar(sessao, p, a, tipo="infra", declarada=a)
    _ligar(sessao, a, tipo="infra", destino_externo="Nuvem X", fonte="ficha:d2")
    apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    mapa = cliente.get(f"/api/ativos/{a['id']}/dependencias")
    impacto = cliente.get(f"/api/impacto/{a['id']}")
    assert mapa.status_code == impacto.status_code == 200
    assert [x["id"] for x in impacto.json()["depende_de"]] == [p["id"]]
    assert [x["nome"] for x in impacto.json()["externos"]] == ["Nuvem X"]
    cliente.cookies.clear()
    assert cliente.get(f"/api/impacto/{a['id']}").status_code == 401