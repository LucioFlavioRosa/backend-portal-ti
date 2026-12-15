"""G1-G4, G7, H2, H3, H5, K1 e a regra de ouro: toda tela conta a mesma base, sem N+1."""

from dataclasses import replace
from datetime import date, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import Ativo, ExcecaoDeTecnologia, SeloAprovacao
from app.banco.tabelas_organizacao import N2, Pessoa
from app.banco.tabelas_vocabulario import Funcao
from app.casos_de_uso import base_do_inventario, ler_telas
from app.configuracao import obter_configuracao
from app.dominio.inventario import AtivoNaBase, Recorte
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
TRIAGEM = ["nao_sei", "nao_sei", "nao_sei", "nao_sei"]
MERCADO = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}
SEM_SABER = {**MERCADO, "quem": "ns"}
TELAS = [
    "/api/inicio",
    "/api/capabilities",
    "/api/tech-for-business",
    "/api/tech-for-tech/onde-roda",
    "/api/tech-for-tech/risco",
    "/api/tech-for-tech/plataformas",
    "/api/tech-for-tech/padroes",
    "/api/avaliacao",
    "/api/busca?q=sistema",
    "/api/ativos",
]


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


def _ativo(cliente, csrf, area, **ajustes):
    ajustes.setdefault("respostas_do_registro", MERCADO)
    ajustes.setdefault("triagem", TRIAGEM)
    return apoio.registrar(cliente, csrf, area.id, **ajustes)


def _da_carga(**ajustes):
    """Ativo como os da carga: sem onde roda declarado e, se o teste quiser, sem torre."""
    ajustes.setdefault("respostas_do_registro", MERCADO)
    ajustes.setdefault("triagem", TRIAGEM)
    return apoio.registrar_como_carga(**ajustes)


def _situacao(sessao, a, situacao):
    sessao.get(Ativo, a["id"]).situacao = situacao
    sessao.flush()


def _inicio(cliente, **params):
    r = cliente.get("/api/inicio", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _ids_em_uso(cliente, **params):
    return set(_inicio(cliente, **params)["numeros"]["sistemas_em_uso"]["ids"])


# -- a base ------------------------------------------------------------------------------


def _a(situacao="em-uso", torre="t1") -> AtivoNaBase:
    return AtivoNaBase(
        id=UUID(int=1),
        nome="x",
        descricao="",
        tipo="sistema",
        situacao=situacao,
        torre_id=torre,
        torre_nome=None,
        n2_id=None,
        n2_nome=None,
        owner=None,
        responsavel_tecnico=None,
        responsavel_negocio=None,
        cmdb=None,
        criticidade=None,
        tolerancia=None,
        camada=None,
        natureza=None,
        natureza_confirmada=False,
        pai_id=None,
        parte_de_id=None,
        subtipo=None,
        modelo_gestao=None,
        gestao_confirmada=False,
        profundidade=None,
        hospedagens=(),
        hospedagem_confirmada=False,
        funcoes=(),
        funcoes_confirmadas=False,
        respostas={},
        perguntas_aplicaveis=frozenset(),
        tecnologias=(),
        usam_como_ferramenta=(),
        na_fila=False,
        motivo_da_fila=None,
        completude=0.0,
        pendencias=0,
        divergencias=(),
        selo="nunca",
        selo_dias_para_vencer=None,
        suporte="sem-dado",
        radar=None,
    )


@pytest.mark.parametrize(
    "situacao,recorte,entra",
    [
        ("em-uso", "ativos", True),
        ("implementacao", "ativos", True),
        ("substituicao", "ativos", True),
        ("confirmar", "ativos", False),
        ("desativado", "ativos", False),
        ("desativado", "todos", True),
        ("confirmar", "confirmar", True),
        ("em-uso", "confirmar", False),
    ],
)
def test_recorte_por_situacao(situacao, recorte, entra):
    assert Recorte(situacao=recorte).contem(_a(situacao)) is entra


def test_recorte_por_torre():
    assert Recorte(torre="t1").contem(_a())
    assert not Recorte(torre="t2").contem(_a())
    assert Recorte().contem(_a())


def test_texto_da_base_diz_ativos(cliente, csrf, area):
    # Daily de 19/11/2026: o status visto é Ativo / Inativo.
    _ativo(cliente, csrf, area)
    texto = _inicio(cliente)["texto_base"]
    assert texto.startswith("Base: ") and " sistemas ativos · fora: " in texto, texto
    assert "implantação" not in texto


def test_g1_inicio_mapa_negocio_e_avaliacao_contam_os_mesmos(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    fora = _ativo(cliente, csrf, area)
    _situacao(sessao, b, "em-uso")
    _situacao(sessao, fora, "confirmar")

    em_uso = _ids_em_uso(cliente)
    assert {a["id"], b["id"]} <= em_uso and fora["id"] not in em_uso

    lista = {x["id"] for x in cliente.get("/api/ativos", params={"situacao": "ativos"}).json()}
    assert lista == em_uso

    r = cliente.get("/api/tech-for-business", params={"agrupar": "status"})
    agrupado = r.json()["agrupado"]
    assert {i["id"] for g in agrupado["grupos"] for i in g["ativos"]} == em_uso

    aval = cliente.get("/api/avaliacao").json()["atividades"][0]["indicadores"][0]
    assert set(aval["ids_ok"]) | set(aval["ids_falta"]) == em_uso


def test_g2_fila_conta_mesmo_fora_da_situacao(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area, respostas_do_registro=SEM_SABER)
    _situacao(sessao, a, "confirmar")
    assert a["id"] in _inicio(cliente)["numeros"]["na_fila"]["ids"]
    assert a["id"] not in _ids_em_uso(cliente)


def test_g2_fila_nao_conta_descontinuado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area, respostas_do_registro=SEM_SABER)
    _situacao(sessao, a, "desativado")
    assert a["id"] not in _inicio(cliente)["numeros"]["na_fila"]["ids"]


def test_g3_sem_responsavel_sai_ao_definir(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    # Quem registra já nasce responsável técnico; o ativo antigo pode não ter ninguém.
    sessao.get(Ativo, a["id"]).responsavel_tecnico_id = None
    sessao.flush()
    assert a["id"] in _inicio(cliente)["numeros"]["sem_responsavel"]["ids"]
    p = Pessoa(nome=f"Pessoa {apoio.sufixo()}", versao=1)
    sessao.add(p)
    sessao.flush()
    sessao.get(Ativo, a["id"]).responsavel_tecnico_id = p.id
    sessao.flush()
    assert a["id"] not in _inicio(cliente)["numeros"]["sem_responsavel"]["ids"]


def test_g4_numero_tem_a_lista_por_tras(cliente, csrf, area):
    _ativo(cliente, csrf, area)
    for numero in _inicio(cliente)["numeros"].values():
        if isinstance(numero, dict):
            assert numero["n"] == len(numero["ids"])


def test_g7_filtro_de_torre_vale_em_todas_as_telas(cliente, csrf, area, sessao):
    t1 = apoio.torre(sessao)
    t2 = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t1.id)
    b = _ativo(cliente, csrf, area, torre_id=t2.id, respostas_do_registro=SEM_SABER)
    params = {"torre": t1.id}
    assert _ids_em_uso(cliente, **params) == {a["id"]}
    assert b["id"] not in _inicio(cliente, **params)["numeros"]["na_fila"]["ids"]
    for rota in TELAS:
        if "busca" in rota:
            continue
        r = cliente.get(rota, params=params)
        assert r.status_code == 200, f"{rota}: {r.text}"
        assert b["id"] not in r.text, rota
    arvore = cliente.get("/api/tech-for-business", params=params).json()["arvore"]
    assert [t["torre"] for t in arvore["torres"]] == [t1.nome]


def test_situacao_inexistente_e_422(cliente, csrf):
    assert cliente.get("/api/inicio", params={"situacao": "x"}).status_code == 422


# -- a ficha e a base não se separam ------------------------------------------------------


def _comparar(cliente, a):
    f = cliente.get(f"/api/ativos/{a['id']}").json()
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"])
    assert linha["completude"] == round(f["completude"] * 100), "completude"
    assert linha["pendencias"] == len(f["pendencias"]), "pendências"
    assert linha["divergencias_abertas"] == len(f["divergencias"]), "divergências"
    assert linha["selo"] == f["selo"]["estado"], "selo"
    assert linha["suporte"] == f["suporte"]["situacao"], "suporte"
    assert linha["radar"] == f["suporte"]["radar"], "radar"
    assert linha["na_fila"] == f["na_fila"], "fila"


def test_base_bate_com_a_ficha_no_ativo_novo(cliente, csrf, area):
    _comparar(cliente, _ativo(cliente, csrf, area))


def test_base_bate_com_a_ficha_com_tudo_preenchido(cliente, csrf, area, sessao):
    b = _ativo(cliente, csrf, area)
    a = _ativo(cliente, csrf, area, triagem=["nao", "nao", "nao", "nao"])
    t = cliente.post(
        "/api/tecnologias",
        json={
            "tipo": "banco",
            "produto": f"Banco {apoio.sufixo()}",
            "versao": "1",
            "fim_suporte_padrao": "2020-01-01",
            "fonte_da_data": "site",
        },
        headers=csrf,
    ).json()
    f = cliente.put(
        f"/api/ativos/{a['id']}/tecnologias",
        json={"versao": a["versao"], "tecnologias": [t["id"]]},
        headers=csrf,
    ).json()
    f = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": f["versao"], "criticidade": "Alta", "tolerancia": "Até 1 semana"},
        headers=csrf,
    ).json()
    f = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": f["versao"],
            "ligacoes": [{"tipo": "dados", "origem_id": a["id"], "destino_id": b["id"]}],
        },
        headers=csrf,
    ).json()
    cliente.put(
        f"/api/ativos/{a['id']}/respostas/o1",
        json={"valor": "Pessoa substituta", "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    _comparar(cliente, a)
    _comparar(cliente, b)
    assert len(cliente.get(f"/api/ativos/{a['id']}").json()["divergencias"]) >= 1


def test_base_bate_com_a_ficha_depois_do_selo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    apoio.deixar_aprovavel(cliente, a["id"])
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    _comparar(cliente, a)
    cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": cliente.get(f"/api/ativos/{a['id']}").json()["versao"], "cmdb_codigo": "C"},
        headers=csrf,
    )
    _comparar(cliente, a)


def test_base_bate_com_a_ficha_em_saas(cliente, csrf, area):
    _comparar(cliente, _ativo(cliente, csrf, area, modelo_gestao="fornecedor"))


def test_base_bate_com_a_ficha_com_excecao_vencida(cliente, csrf, area, sessao):
    t = _tecnologia(cliente, csrf)
    a = _instalado(cliente, csrf, area, t)
    cliente.post(
        f"/api/ativos/{a['id']}/excecoes",
        json={
            "tecnologia_id": t["id"],
            "valida_ate": "2099-01-01",
            "justificativa": "Migração planejada para 2027",
        },
        headers=csrf,
    )
    apoio.deixar_aprovavel(cliente, a["id"])
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    _comparar(cliente, a)
    e = sessao.scalars(select(ExcecaoDeTecnologia).where(ExcecaoDeTecnologia.ativo_id == a["id"]))
    e.first().valida_ate = date.today() - timedelta(days=1)
    # A exceção só derruba o selo se venceu depois da aprovação.
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).first()
    z.aprovado_em -= timedelta(days=30)
    sessao.flush()
    _comparar(cliente, a)
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"])
    assert (linha["selo"], linha["suporte"]) == ("verificar", "sem")


def test_base_bate_com_a_ficha_quando_o_suporte_vence_depois_da_aprovacao(
    cliente, csrf, area, sessao
):
    ontem = date.today() - timedelta(days=1)
    t = _tecnologia(cliente, csrf, padrao=ontem.isoformat())
    a = _instalado(cliente, csrf, area, t)
    apoio.deixar_aprovavel(cliente, a["id"])
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).first()
    z.aprovado_em -= timedelta(days=30)
    sessao.flush()
    _comparar(cliente, a)
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"])
    assert linha["selo"] == "verificar"


def test_ca3_a_profunda_aprovada_ha_9_meses_segue_aprovada_na_ficha_e_na_base(
    cliente, csrf, area, sessao
):
    """O prazo do selo é 12 meses para todos (P89): antes, a Profunda vencia em 6."""
    a = _ativo(cliente, csrf, area)
    # Na Profunda antes de aprovar: a aprovação grava a profundidade, e era dela que vinha o prazo.
    sessao.get(Ativo, a["id"]).profundidade = "profunda"
    sessao.flush()
    apoio.deixar_aprovavel(cliente, a["id"])
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    gravada = select(SeloAprovacao.profundidade).where(SeloAprovacao.ativo_id == a["id"])
    assert sessao.scalars(gravada).first() == "profunda"
    z = sessao.scalars(select(SeloAprovacao).where(SeloAprovacao.ativo_id == a["id"])).first()
    z.aprovado_em -= timedelta(days=270)
    sessao.flush()
    _comparar(cliente, a)
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"])
    assert linha["selo"] == "aprovado"


def test_base_bate_com_a_ficha_em_resposta_calculada_das_ligacoes(cliente, csrf, area):
    b = _ativo(cliente, csrf, area)
    a = _ativo(cliente, csrf, area, triagem=["sim", "sim", "sim", "sim"])
    pendentes = cliente.get(f"/api/ativos/{a['id']}").json()["pendencias"]
    assert "d1" in {p["chave"] for p in pendentes}
    _comparar(cliente, a)
    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": a["versao"],
            "ligacoes": [{"tipo": "dados", "origem_id": a["id"], "destino_id": b["id"]}],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert "d1" not in {p["chave"] for p in r.json()["pendencias"]}
    _comparar(cliente, a)


def test_base_bate_com_a_ficha_com_impacto_declarado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    f = sessao.scalars(select(Funcao.id).limit(1)).first()
    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": a["versao"],
            "ligacoes": [],
            "funcoes_afetadas": [{"funcao_id": f, "grau": "para"}],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    _comparar(cliente, a)
    pendentes = cliente.get(f"/api/ativos/{a['id']}").json()["pendencias"]
    assert "d3" not in {p["chave"] for p in pendentes}


# -- /api/ativos ---------------------------------------------------------------------------


def _na_lista(cliente, **params):
    r = cliente.get("/api/ativos", params=params)
    assert r.status_code == 200, r.text
    return [x["id"] for x in r.json()]


def test_lista_filtra_por_natureza_camada_e_hospedagem(cliente, csrf, area):
    a = _da_carga(modelo_gestao="fornecedor")
    b = _da_carga()
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"])
    assert a["id"] in _na_lista(cliente, natureza=linha["natureza"])
    assert a["id"] not in _na_lista(cliente, natureza="modulo")
    assert a["id"] in _na_lista(cliente, camada=linha["camada_arquitetura"])
    assert a["id"] not in _na_lista(cliente, camada="nao-existe")
    assert _na_lista(cliente, hospedagem="saas") == [a["id"]]
    assert b["id"] in _na_lista(cliente, hospedagem="confirmar")


def test_lista_sem_recorte_traz_todas_as_situacoes(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    _situacao(sessao, a, "desativado")
    assert a["id"] in _na_lista(cliente)
    assert a["id"] not in _na_lista(cliente, situacao="ativos")


def test_lista_pagina_de_50_em_50(cliente, csrf, area):
    for _ in range(51):
        _ativo(cliente, csrf, area)
    todos = _na_lista(cliente)
    assert _na_lista(cliente, pagina=1) == todos[:50]
    assert _na_lista(cliente, pagina=2) == todos[50:100]
    assert len(todos) > 50


# -- sem N+1 ------------------------------------------------------------------------------


def _contar(sessao, cliente, rota):
    consultas = []

    def anotar(_conn, _cursor, statement, *_):
        if statement.lstrip().lower().startswith("select"):
            consultas.append(statement)

    conexao = sessao.connection()
    event.listen(conexao, "before_cursor_execute", anotar)
    try:
        r = cliente.get(rota)
    finally:
        event.remove(conexao, "before_cursor_execute", anotar)
    assert r.status_code == 200, f"{rota}: {r.text}"
    return len(consultas)


@pytest.mark.parametrize("rota", TELAS)
def test_consultas_nao_crescem_com_o_numero_de_ativos(cliente, csrf, area, sessao, rota):
    for _ in range(2):
        _ativo(cliente, csrf, area)
    poucos = _contar(sessao, cliente, rota)
    for _ in range(8):
        _ativo(cliente, csrf, area)
    muitos = _contar(sessao, cliente, rota)
    assert muitos == poucos, f"{rota}: {poucos} → {muitos}"
    assert muitos <= 40, f"{rota}: {muitos} consultas"


def test_a_base_tem_numero_fixo_de_consultas(sessao, cliente, csrf, area):
    for _ in range(3):
        _ativo(cliente, csrf, area)
    consultas = []

    def anotar(_conn, _cursor, statement, *_):
        consultas.append(statement)

    conexao = sessao.connection()
    event.listen(conexao, "before_cursor_execute", anotar)
    try:
        base_do_inventario.carregar(sessao)
    finally:
        event.remove(conexao, "before_cursor_execute", anotar)
    # 26: a sugestão da varredura em conflito (V2); 28: o uso medido e os rótulos de situação (V3).
    # 29: a torre dos BPs e os itens dela. Cada uma é uma leitura só, a mesma para a base toda.
    assert len(consultas) <= 29


# -- telas --------------------------------------------------------------------------------


def _com_funcao(cliente, csrf, a, sessao):
    from app.banco.tabelas_vocabulario import Funcao

    f = sessao.scalars(select(Funcao.id).limit(1)).first()
    v = cliente.get(f"/api/ativos/{a['id']}").json()["versao"]
    r = cliente.put(
        f"/api/ativos/{a['id']}/funcoes",
        json={"versao": v, "funcoes": [f], "funcoes_confirmadas": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return f


def test_negocio_arvore_mostra_torre_n2_e_vazios(cliente, csrf, area, sessao):
    t = apoio.torre(sessao)
    n = N2(id=f"n2-{apoio.sufixo()}", torre_id=t.id, nome="N2 Um", owner="Owner", versao=1)
    vazio = N2(id=f"n2-{apoio.sufixo()}", torre_id=t.id, nome="N2 Vazio", versao=1)
    sessao.add_all([n, vazio])
    sessao.flush()
    a = _ativo(cliente, csrf, area, torre_id=t.id, n2_id=n.id)
    b = _da_carga(torre_id=t.id)
    arvore = cliente.get("/api/tech-for-business", params={"torre": t.id}).json()["arvore"]
    [torre] = arvore["torres"]
    assert torre["n_ativos"] == 2
    por_nome = {x["n2"]: x for x in torre["n2"]}
    assert [i["id"] for i in por_nome["N2 Um"]["ativos"]] == [a["id"]]
    assert por_nome["N2 Vazio"]["n_ativos"] == 0
    assert por_nome["N2 Vazio"]["owner"] == "A definir"
    assert [i["id"] for i in torre["sem_n2"]] == [b["id"]]


def _ids_na_arvore(cliente):
    arvore = cliente.get("/api/tech-for-business").json()["arvore"]
    return {
        i["id"]
        for t in arvore["torres"]
        for lista in [t["sem_n2"], *(x["ativos"] for x in t["n2"])]
        for i in lista
    }


def test_g1_ativo_com_n2_movido_para_outra_torre_nao_some_da_arvore(cliente, csrf, area, sessao):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    n = N2(id=f"n2-{apoio.sufixo()}", torre_id=t2.id, nome="N2 Movido", owner="Owner", versao=1)
    sessao.add(n)
    sessao.flush()
    a = _ativo(cliente, csrf, area, torre_id=t1.id)
    sessao.get(Ativo, a["id"]).n2_id = n.id
    sessao.flush()
    assert a["id"] in _ids_na_arvore(cliente)
    assert _ids_na_arvore(cliente) == _ids_em_uso(cliente)
    arvore = cliente.get("/api/tech-for-business", params={"torre": t1.id}).json()["arvore"]
    [torre] = arvore["torres"]
    assert [x["n2"] for x in torre["n2"] if x["n_ativos"]] == ["N2 Movido"]


def test_g1_ativo_de_torre_inativa_nao_some_da_arvore(cliente, csrf, area, sessao):
    t = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    t.ativo = False
    sessao.flush()
    assert a["id"] in _ids_na_arvore(cliente)
    assert _ids_na_arvore(cliente) == _ids_em_uso(cliente)
    nomes = [x["torre"] for x in cliente.get("/api/tech-for-business").json()["arvore"]["torres"]]
    assert t.nome in nomes


def test_n2_apagado_depois_da_fotografia_nao_derruba_a_arvore(sessao):
    """A tela pode sair de uma base de até 10 s atrás, com a tabela de N2 já mudada."""
    a = replace(_a(torre=None), n2_id="n2-apagado", n2_nome="N2 Antigo", owner="Owner Antigo")
    arvore = ler_telas._arvore(sessao, [a], Recorte())
    sem_torre = next(t for t in arvore.torres if t.torre == "Sem torre")
    [no] = sem_torre.n2
    assert (no.id, no.n2, no.owner, no.n_ativos) == ("n2-apagado", "N2 Antigo", "Owner Antigo", 1)


def test_n2_de_mesmo_nome_em_torres_diferentes_tem_ids_diferentes(cliente, csrf, area, sessao):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    n1 = N2(id=f"n2-{apoio.sufixo()}", torre_id=t1.id, nome="Infra", owner="Mesmo", versao=1)
    n2 = N2(id=f"n2-{apoio.sufixo()}", torre_id=t2.id, nome="Infra", owner="Mesmo", versao=1)
    sessao.add_all([n1, n2])
    sessao.flush()
    arvore = cliente.get("/api/tech-for-business").json()["arvore"]
    ids = {x["id"] for t in arvore["torres"] for x in t["n2"] if x["n2"] == "Infra"}
    assert ids == {n1.id, n2.id}


def test_torre_inativa_e_vazia_nao_aparece(cliente, csrf, sessao):
    t = apoio.torre(sessao)
    t.ativo = False
    sessao.flush()
    nomes = [x["torre"] for x in cliente.get("/api/tech-for-business").json()["arvore"]["torres"]]
    assert t.nome not in nomes


def test_titulo_da_torre_e_o_lider_e_nao_repete_o_nome(cliente, csrf, sessao):
    t = apoio.torre(sessao)
    # O texto antigo não aparece mais: o líder é o de `lider_da_torre` (CA-284).
    t.lider = "Texto antigo"
    apoio.lider(sessao, t.id, "Liderança Um")
    arvore = cliente.get("/api/tech-for-business", params={"torre": t.id}).json()["arvore"]
    [torre] = arvore["torres"]
    assert (torre["titulo"], torre["lider"], torre["torre"]) == ("", "Liderança Um", t.nome)


def test_negocio_mostra_quem_nao_tem_torre(cliente, csrf, area):
    a = _da_carga(torre_id=None)
    arvore = cliente.get("/api/tech-for-business").json()["arvore"]
    sem = next(t for t in arvore["torres"] if t["torre"] == "Sem torre")
    assert a["id"] in [i["id"] for i in sem["sem_n2"]]


def test_agrupar_por_area_nao_existe_mais(cliente, csrf):  # o csrf abre a sessão
    r = cliente.get("/api/tech-for-business", params={"agrupar": "area"})
    assert r.status_code == 422


def test_onde_roda_separa_confirmado_de_proposto(cliente, csrf, area):
    a = _da_carga(modelo_gestao="fornecedor")
    d = cliente.get("/api/tech-for-tech/onde-roda").json()
    assert d["resumo"]["proposta"] == 1
    cel = next(c for c in d["celulas"] if a["id"] in c["ids"])
    assert cel["host"] == "saas"
    r = cliente.put(
        f"/api/ativos/{a['id']}/hospedagem",
        json={"versao": a["versao"], "hospedagens": ["azure"], "hospedagem_confirmada": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    d = cliente.get("/api/tech-for-tech/onde-roda").json()
    assert d["resumo"]["declarado"] == 1
    assert d["resumo"]["proposta"] == 0


def _tecnologia(cliente, csrf, padrao="2020-01-01"):
    return cliente.post(
        "/api/tecnologias",
        json={
            "tipo": "banco",
            "produto": f"Banco {apoio.sufixo()}",
            "versao": "1",
            "fim_suporte_padrao": padrao,
            "fonte_da_data": "site",
        },
        headers=csrf,
    ).json()


def _instalado(cliente, csrf, area, *tecs, criticidade=None):
    a = _ativo(cliente, csrf, area)
    f = cliente.put(
        f"/api/ativos/{a['id']}/hospedagem",
        json={"versao": a["versao"], "hospedagens": ["azure"], "hospedagem_confirmada": True},
        headers=csrf,
    ).json()
    f = cliente.put(
        f"/api/ativos/{a['id']}/tecnologias",
        json={"versao": f["versao"], "tecnologias": [t["id"] for t in tecs]},
        headers=csrf,
    ).json()
    if criticidade:
        cliente.patch(
            f"/api/ativos/{a['id']}/paisagem",
            json={"versao": f["versao"], "criticidade": criticidade},
            headers=csrf,
        )
    return a


def test_risco_cruza_criticidade_e_suporte(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _instalado(cliente, csrf, area, t, criticidade="Alta")
    b = _da_carga(modelo_gestao="fornecedor")
    d = cliente.get("/api/tech-for-tech/risco").json()
    cel = next(c for c in d["celulas"] if a["id"] in c["ids"])
    assert (cel["criticidade"], cel["suporte"], cel["quente"]) == ("Alta", "sem", True)
    assert a["id"] in d["criticos_sem_suporte"]
    assert "crítico" in d["frase"]
    assert d["nao_se_aplica"] >= 1
    assert b["id"] not in str(d["celulas"])
    [linha] = [x for x in d["linha_do_tempo"]["linhas"] if x["tecnologia_id"] == t["id"]]
    assert linha["sistemas"] == [a["id"]]
    assert linha["criticos"] == [a["id"]]
    assert a["id"] in _inicio(cliente)["numeros"]["criticos_sem_suporte"]["ids"]


def test_risco_mostra_a_excecao(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _instalado(cliente, csrf, area, t)
    r = cliente.post(
        f"/api/ativos/{a['id']}/excecoes",
        json={
            "tecnologia_id": t["id"],
            "valida_ate": "2099-01-01",
            "justificativa": "Migração planejada para 2027",
        },
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    assert a["id"] in cliente.get("/api/tech-for-tech/risco").json()["com_excecao"]


def test_padroes_mostra_o_radar_e_o_uso(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _instalado(cliente, csrf, area, t)
    d = cliente.get("/api/tech-for-tech/padroes").json()
    assert [x["radar"] for x in d["aneis"]] == ["adotar", "manter", "evitar", "proibido"]
    item = next(i for an in d["aneis"] for i in an["itens"] if i["id"] == t["id"])
    assert item["n_ativos"] == 1
    assert item["decidido"] is False
    assert a["id"] in d["padroes_em_uso"]["proibido"]
    assert d["n_proposta"] >= 1


def test_avaliacao_tem_as_seis_atividades_e_as_contas_batem(cliente, csrf, area):
    _ativo(cliente, csrf, area)
    d = cliente.get("/api/avaliacao").json()
    assert len(d["atividades"]) == 6
    for atividade in d["atividades"]:
        for i in atividade["indicadores"]:
            assert i["n_ok"] + i["n_falta"] == i["n_base"]
            assert len(i["ids_ok"]) == i["n_ok"] and len(i["ids_falta"]) == i["n_falta"]
    assert d["destaques"]["pontos"]


def test_avaliacao_cmdb_nao_cobra_de_quem_e_isolado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).modelo_gestao = "isolada"
    sessao.flush()
    i = next(
        x
        for at in cliente.get("/api/avaliacao").json()["atividades"]
        for x in at["indicadores"]
        if x["label"] == "Código na CMDB informado"
    )
    assert a["id"] not in i["ids_falta"]


def test_risco_por_tecnologia_traz_radar_criticidade_e_excecao(cliente, csrf, area):
    t = _tecnologia(cliente, csrf)
    a = _instalado(cliente, csrf, area, t, criticidade="Alta")
    b = _instalado(cliente, csrf, area, t)
    r = cliente.post(
        f"/api/ativos/{b['id']}/excecoes",
        json={
            "tecnologia_id": t["id"],
            "valida_ate": "2099-01-01",
            "justificativa": "Migração planejada para 2027",
        },
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    d = cliente.get("/api/tech-for-tech/risco").json()["linha_do_tempo"]["linhas"]
    [linha] = [x for x in d if x["tecnologia_id"] == t["id"]]
    assert (linha["status"], linha["radar"]) == ("sem", t["radar"])
    por_id = {x["id"]: x for x in linha["ativos"]}
    assert (por_id[a["id"]]["criticidade"], por_id[a["id"]]["com_excecao"]) == ("Alta", False)
    # FN-1: o registro exige a criticidade; o corpo dos testes traz Média.
    assert (por_id[b["id"]]["criticidade"], por_id[b["id"]]["com_excecao"]) == ("Média", True)


def _indicador(cliente, rotulo):
    return next(
        x
        for at in cliente.get("/api/avaliacao").json()["atividades"]
        for x in at["indicadores"]
        if x["label"] == rotulo
    )


def test_avaliacao_nao_cobra_sla_que_a_ficha_nao_pergunta(cliente, csrf, area):
    """O SLA (o8) saiu da ficha com a 0042: o indicador fica sem base (extensão da P88)."""
    profunda = ["sim", "sim", "sim", "sim"]
    pedido = _ativo(cliente, csrf, area, triagem=profunda, modelo_gestao="ti")
    isolado = _ativo(cliente, csrf, area, triagem=profunda, modelo_gestao="isolada")
    i = _indicador(cliente, "SLA do fornecedor registrado (fichas profundas)")
    for a in (pedido, isolado):
        assert a["id"] not in i["ids_falta"]
        assert a["id"] not in i["ids_ok"]


# -- permissão ----------------------------------------------------------------------------


@pytest.mark.parametrize("rota", TELAS)
def test_toda_tela_pede_sessao(cliente, rota):
    assert cliente.get(rota).status_code == 401


@pytest.mark.parametrize("rota", [t for t in TELAS if t != "/api/inicio"])
def test_quem_so_le_ve_todas_as_telas(cliente, sessao, rota):
    """Menos o painel de pendências, que é do Owner e do superusuário (P115)."""
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(rota).status_code == 200


@pytest.mark.parametrize("rota", TELAS)
def test_sem_papel_nao_ve(cliente, sessao, rota):
    apoio.entra_com_papel(cliente, sessao, None)
    assert cliente.get(rota).status_code == 403
