"""§9 e §10 pela API: I5, F7, F8, F9, I6, quem pede não decide e a divergência que reabre."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel
from app.banco.tabelas_ativos import Ativo, PedidoDeReclassificacao, Triagem
from app.configuracao import obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
MERCADO = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}
DESENVOLVIDA = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}
SEM_SABER = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ns"}
PRODUTO = {"produto": "nao"}
TRIAGEM = ["nao_sei", "nao_sei", "nao_sei", "nao_sei"]
JUSTIFICATIVA = "A TI assumiu o desenvolvimento em 2026"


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
    return apoio.registrar(
        cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=MERCADO, **ajustes
    )


def _ficha(cliente, a):
    return cliente.get(f"/api/ativos/{a['id']}").json()


def _corpo(area, **ajustes):
    return {
        "respostas_do_registro": DESENVOLVIDA,
        "modelo_gestao": "ti",
        "areas": [str(area.id)],
        "produto": PRODUTO,
        "triagem": ["sim", "sim", "sim", "nao_sei"],
        "justificativa": JUSTIFICATIVA,
        **ajustes,
    }


def _pedir(cliente, csrf, a, area, **ajustes):
    return cliente.post(
        f"/api/ativos/{a['id']}/reclassificacoes", json=_corpo(area, **ajustes), headers=csrf
    )


def _decidir(cliente, h, pid, aprovar=True, motivo=None):
    return cliente.post(
        f"/api/reclassificacoes/{pid}/decisao",
        json={"aprovar": aprovar, "motivo": motivo},
        headers=h,
    )


def _arquitetura(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao, "arquitetura")


def _historico(cliente, a):
    return [i["texto"] for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()]


def _na_fila(cliente, csrf, area):
    return apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER)


# -- fila ------------------------------------------------------------------------------


def test_fila_lista_com_o_motivo(cliente, csrf, area):
    a = _na_fila(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    itens = {i["id"]: i for i in cliente.get("/api/fila-de-classificacao").json()}
    assert a["id"] in itens and b["id"] not in itens
    assert itens[a["id"]]["motivo"].startswith("Falta saber: ")


def test_fila_nao_lista_descontinuado(cliente, csrf, area):
    a = _na_fila(cliente, csrf, area)
    cliente.post(f"/api/ativos/{a['id']}/desativacao", json={"versao": a["versao"]}, headers=csrf)
    ids = [i["id"] for i in cliente.get("/api/fila-de-classificacao").json()]
    assert a["id"] not in ids


def _concluir(cliente, h, a, area, **ajustes):
    corpo = _corpo(area, **ajustes)
    corpo.pop("justificativa")
    return cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=h)


def test_i5_concluir_tira_da_fila_e_grava_declarada(cliente, csrf, area, sessao):
    a = _na_fila(cliente, csrf, area)
    r = _concluir(cliente, csrf, a, area)
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["na_fila"] is False
    assert f["classificacao"]["natureza"] == "desenvolvida"
    assert f["classificacao"]["origem"] == "fila"
    assert f["classificacao"]["natureza_confirmada"] is True
    assert f["triagem"]["origens"] == ["declarada"] * 4
    assert a["id"] not in [i["id"] for i in cliente.get("/api/fila-de-classificacao").json()]
    assert any("Classificação concluída por" in t for t in _historico(cliente, a))


def test_concluir_guarda_a_triagem_anterior(cliente, csrf, area, sessao):
    a = _na_fila(cliente, csrf, area)
    _concluir(cliente, csrf, a, area)
    n = sessao.scalar(select(func.count()).select_from(Triagem).where(Triagem.ativo_id == a["id"]))
    assert n == 2


def test_concluir_quem_nao_esta_na_fila_e_409(cliente, csrf, area):
    assert _concluir(cliente, csrf, _ativo(cliente, csrf, area), area).status_code == 409


def test_concluir_com_nao_sei_continua_recusando(cliente, csrf, area):
    a = _na_fila(cliente, csrf, area)
    r = _concluir(cliente, csrf, a, area, respostas_do_registro=SEM_SABER)
    assert r.status_code == 422
    assert "Para concluir" in r.json()["detalhe"]


def test_a_recusa_de_concluir_lista_todas_as_respostas_nao_sei(cliente, csrf, area):
    """README de refinamento de campos, B4: a mensagem não para na primeira."""
    a = _na_fila(cliente, csrf, area)
    respostas = {"campo": "ns", "dentro": "ns", "quem": "ns"}
    r = _concluir(cliente, csrf, a, area, respostas_do_registro=respostas)
    assert r.status_code == 422
    assert r.json()["detalhe"].endswith(
        "Falta saber: quem construiu, se roda dentro de outro sistema, "
        "se conversa com equipamentos de campo."
    )


def test_concluir_pede_a_bandeira(cliente, csrf, area, sessao):
    a = _na_fila(cliente, csrf, area)
    h = apoio.entra_com_papel(cliente, sessao, "leitura")
    assert _concluir(cliente, h, a, area).status_code == 403


# -- pedir -----------------------------------------------------------------------------


def test_f8_pedir_nao_muda_a_natureza_e_mostra_antes_e_depois(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _pedir(cliente, csrf, a, area)
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["classificacao"]["natureza"] == "produto_mercado"
    p = f["reclassificacao_pendente"]
    assert p["natureza"] == "desenvolvida"
    assert p["natureza_antes"] == "produto_mercado"
    assert p["profundidade"] == "profunda"
    assert p["justificativa"] == JUSTIFICATIVA
    assert any("Reclassificação pedida por" in t for t in _historico(cliente, a))


@pytest.mark.parametrize("justificativa", ["", "curta", "         x"])
def test_f7_justificativa_curta_e_422(cliente, csrf, area, justificativa, sessao):
    a = _ativo(cliente, csrf, area)
    assert _pedir(cliente, csrf, a, area, justificativa=justificativa).status_code == 422
    n = sessao.scalar(select(func.count()).select_from(PedidoDeReclassificacao))
    assert n == 0


def test_um_pendente_por_ativo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    _pedir(cliente, csrf, a, area)
    r = _pedir(cliente, csrf, a, area)
    assert r.status_code == 409
    assert "aguardando a Arquitetura" in r.json()["detalhe"]


def test_na_fila_conclui_em_vez_de_pedir(cliente, csrf, area):
    assert _pedir(cliente, csrf, _na_fila(cliente, csrf, area), area).status_code == 409


def test_nao_pode_ficar_dentro_dele_mesmo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    resp = {"campo": "nao", "dentro": "sim", "pai": a["id"], "quemDentro": "mesmo"}
    r = _pedir(cliente, csrf, a, area, respostas_do_registro=resp)
    assert r.status_code == 422
    assert "dentro dele mesmo" in r.json()["detalhe"]


def test_nao_pode_criar_ciclo_de_modulos(cliente, csrf, area):
    pai = _ativo(cliente, csrf, area)
    resp = {"campo": "nao", "dentro": "sim", "pai": pai["id"], "quemDentro": "mesmo"}
    filho = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=resp)
    volta = {"campo": "nao", "dentro": "sim", "pai": filho["id"], "quemDentro": "mesmo"}
    assert _pedir(cliente, csrf, pai, area, respostas_do_registro=volta).status_code == 422


def test_f9_paisagem_continua_recusando_a_classificacao(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "natureza": "desenvolvida"},
        headers=csrf,
    )
    assert r.status_code == 422
    assert "reclassificação" in r.json()["detalhe"]


def test_i6_pedido_pendente_bloqueia_o_selo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    f = _pedir(cliente, csrf, a, area).json()
    assert "reclassificação pendente" in f["selo"]["bloqueio"]
    r = cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf)
    assert r.status_code == 409
    assert "reclassificação pendente" in r.json()["detalhe"]


def test_pedir_pede_a_bandeira_e_a_edicao(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    h = apoio.entra_com_papel(cliente, sessao, "leitura")
    assert _pedir(cliente, h, a, area).status_code == 403
    h = apoio.entra_com_papel(cliente, sessao, "gestor_torre", irrestrito=False)
    assert _pedir(cliente, h, a, area).status_code == 403


# -- decidir ---------------------------------------------------------------------------


def _pedido(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _pedir(cliente, csrf, a, area)
    assert r.status_code == 201, r.text
    return a, r.json()["reclassificacao_pendente"]


def test_quem_pede_nao_decide(cliente, csrf, area):
    a, p = _pedido(cliente, csrf, area)
    assert p["pode_decidir"] is False
    assert p["pedido_por_mim"] is True
    r = _decidir(cliente, csrf, p["id"])
    assert r.status_code == 409
    assert "não decide" in r.json()["detalhe"]
    assert _ficha(cliente, a)["classificacao"]["natureza"] == "produto_mercado"


def test_aprovar_aplica_tudo(cliente, csrf, area, sessao):
    a, p = _pedido(cliente, csrf, area)
    outra = apoio.area(sessao)
    h = _arquitetura(cliente, sessao)
    assert _ficha(cliente, a)["reclassificacao_pendente"]["pode_decidir"] is True
    # Ajustes pós-teste, C1: a lista diz de quem é o pedido, para a tela explicar quem decide.
    lista = cliente.get("/api/reclassificacoes", params={"situacao": "pendente"}).json()
    assert {x["id"]: x["pedido_por_mim"] for x in lista}[p["id"]] is False
    x = sessao.get(PedidoDeReclassificacao, p["id"])
    x.areas = [outra.id]
    sessao.get(Ativo, a["id"]).gestao_confirmada = False
    sessao.flush()
    r = _decidir(cliente, h, p["id"])
    assert r.status_code == 200, r.text
    f = r.json()
    c = f["classificacao"]
    assert c["natureza"] == "desenvolvida"
    assert c["modelo_gestao"] == "ti"
    assert c["gestao_confirmada"] is True
    assert c["profundidade"] == "profunda"
    assert c["origem"] == "reclassificada"
    assert [ar["id"] for ar in f["paisagem"]["areas"]] == [str(outra.id)]
    assert f["triagem"]["respostas"] == ["sim", "sim", "sim", "nao_sei"]
    assert f["triagem"]["origens"] == ["declarada"] * 4
    assert f["reclassificacao_pendente"] is None
    assert any("Reclassificação aprovada por" in t and "→" in t for t in _historico(cliente, a))


def test_aprovar_quebra_o_selo_e_libera_aprovar_de_novo(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    apoio.deixar_aprovavel(cliente, a["id"])
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    p = _pedir(cliente, csrf, a, area).json()["reclassificacao_pendente"]
    h = _arquitetura(cliente, sessao)
    f = _decidir(cliente, h, p["id"]).json()
    assert f["selo"]["estado"] == "verificar"
    assert "Classificação alterada" in f["selo"]["motivos"][0]
    # A ficha nova (Profunda) traz perguntas novas; respondidas, o selo pode ser aprovado de novo.
    assert f["selo"]["bloqueio"].endswith("obrigatórias pendentes")
    apoio.deixar_aprovavel(cliente, a["id"])
    assert _ficha(cliente, a)["selo"]["bloqueio"] is None


def test_recusar_mantem_tudo_e_registra(cliente, csrf, area, sessao):
    a, p = _pedido(cliente, csrf, area)
    h = _arquitetura(cliente, sessao)
    r = _decidir(cliente, h, p["id"], aprovar=False, motivo="Continua com o fornecedor")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["classificacao"]["natureza"] == "produto_mercado"
    assert f["classificacao"]["origem"] == "registro"
    assert f["reclassificacao_pendente"] is None
    assert any("Reclassificação recusada por" in t for t in _historico(cliente, a))
    x = sessao.get(PedidoDeReclassificacao, p["id"])
    assert x.motivo_da_decisao == "Continua com o fornecedor"
    assert x.decidido_em is not None


def test_recusado_deixa_pedir_de_novo(cliente, csrf, area, sessao):
    a, p = _pedido(cliente, csrf, area)
    _decidir(cliente, _arquitetura(cliente, sessao), p["id"], aprovar=False)
    h = apoio.entra_com_papel(cliente, sessao)
    assert _pedir(cliente, h, a, area).status_code == 201


def test_decidir_duas_vezes_e_409(cliente, csrf, area, sessao):
    _a, p = _pedido(cliente, csrf, area)
    h = _arquitetura(cliente, sessao)
    assert _decidir(cliente, h, p["id"]).status_code == 200
    assert _decidir(cliente, h, p["id"]).status_code == 409


def test_pedido_inexistente_e_404(cliente, csrf):
    r = _decidir(cliente, csrf, "00000000-0000-4000-8000-000000000000")
    assert r.status_code == 404


def test_decidir_pede_a_bandeira(cliente, csrf, area, sessao):
    _a, p = _pedido(cliente, csrf, area)
    h = apoio.entra_com_papel(cliente, sessao, "levantamento")
    assert _decidir(cliente, h, p["id"]).status_code == 403


def test_caixa_filtra_por_situacao(cliente, csrf, area, sessao):
    _a, p = _pedido(cliente, csrf, area)
    b, q = _pedido(cliente, csrf, area)
    h = _arquitetura(cliente, sessao)
    _decidir(cliente, h, q["id"], aprovar=False)

    def ids(situacao):
        r = cliente.get("/api/reclassificacoes", params={"situacao": situacao})
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()]

    assert p["id"] in ids("pendente") and q["id"] not in ids("pendente")
    assert q["id"] in ids("recusado")
    assert cliente.get("/api/reclassificacoes", params={"situacao": "x"}).status_code == 422
    assert b["id"]


def test_permissoes_na_ficha(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _ficha(cliente, a)["permissoes"]
    assert p["pedir_reclassificacao"] is True
    assert p["concluir_classificacao"] is True
    apoio.entra_com_papel(cliente, sessao, "leitura")
    p = _ficha(cliente, a)["permissoes"]
    assert p["pedir_reclassificacao"] is False
    assert p["concluir_classificacao"] is False


# -- divergência -----------------------------------------------------------------------


def _com_divergencia_de_triagem(cliente, csrf, area):
    a = apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=["nao", "nao_sei", "nao_sei", "nao_sei"],
        respostas_do_registro=MERCADO,
    )
    f = _ficha(cliente, a)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": f["versao"], "criticidade": "Alta"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert "tri0" in [d["id"] for d in r.json()["divergencias"]]
    return a


def _corrigir(cliente, h, a, did, opcao):
    return cliente.post(
        f"/api/ativos/{a['id']}/divergencias/{did}/correcao", json={"opcao": opcao}, headers=h
    )


def _divergencia(f, did):
    return next((d for d in f["divergencias"] if d["id"] == did), None)


def _divergencias_na_base(cliente, a):
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == a["id"])
    return linha["divergencias_abertas"]


def test_corrigir_a_triagem_vira_pedido_e_a_divergencia_aguarda_a_arquitetura(cliente, csrf, area):
    """§8.5 e README de refinamento (B3): só o pedido aceito tira a divergência de aberta."""
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    antes = _divergencias_na_base(cliente, a)
    r = _corrigir(cliente, csrf, a, "tri0", "triagem")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["triagem"]["respostas"][0] == "nao"
    p = f["reclassificacao_pendente"]
    assert p["divergencia_id"] == "tri0"
    assert "Gerado ao resolver divergência" in p["justificativa"]
    d = _divergencia(f, "tri0")
    assert d is not None, "a divergência sumiu antes da decisão"
    assert d["aguardando_reclassificacao"] is True
    assert _divergencias_na_base(cliente, a) == antes


def test_divergencia_sem_pedido_nao_aguarda(cliente, csrf, area):
    f = _ficha(cliente, _com_divergencia_de_triagem(cliente, csrf, area))
    assert _divergencia(f, "tri0")["aguardando_reclassificacao"] is False


def test_a_opcao_de_triagem_diz_que_pede_reclassificacao(cliente, csrf, area):
    f = _ficha(cliente, _com_divergencia_de_triagem(cliente, csrf, area))
    rotulos = [o["rotulo"] for o in _divergencia(f, "tri0")["opcoes_de_correcao"]]
    assert "Pedir reclassificação (pergunta 1 = Sim)" in rotulos


def test_recusar_reabre_a_divergencia_que_gerou_o_pedido(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    p = _corrigir(cliente, csrf, a, "tri0", "triagem").json()["reclassificacao_pendente"]
    f = _decidir(cliente, _arquitetura(cliente, sessao), p["id"], aprovar=False).json()
    assert _divergencia(f, "tri0")["aguardando_reclassificacao"] is False
    assert any("volta a ficar aberta" in t for t in _historico(cliente, a))


def test_depois_de_recusar_da_para_justificar_e_pedir_de_novo(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    p = _corrigir(cliente, csrf, a, "tri0", "triagem").json()["reclassificacao_pendente"]
    f = _decidir(cliente, _arquitetura(cliente, sessao), p["id"], aprovar=False).json()
    h = apoio.entra_com_papel(cliente, sessao)
    assert _corrigir(cliente, h, a, "tri0", "triagem").status_code == 200
    q = _ficha(cliente, a)["reclassificacao_pendente"]
    _decidir(cliente, _arquitetura(cliente, sessao), q["id"], aprovar=False)
    h = apoio.entra_com_papel(cliente, sessao)
    d = next(d for d in f["divergencias"] if d["id"] == "tri0")
    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/tri0/resolucao",
        json={"assinatura": d["assinatura"], "justificativa": "Conferido com a área responsável"},
        headers=h,
    )
    assert r.status_code == 200, r.text


def test_aprovar_a_correcao_resolve_a_divergencia(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    p = _corrigir(cliente, csrf, a, "tri0", "triagem").json()["reclassificacao_pendente"]
    f = _decidir(cliente, _arquitetura(cliente, sessao), p["id"]).json()
    assert f["triagem"]["respostas"][0] == "sim"
    assert "tri0" not in [d["id"] for d in f["divergencias"]]


def test_corrigir_a_gestao_vira_pedido_com_a_gestao_indicada(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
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
    r = _corrigir(cliente, csrf, a, "gest-o2", "gestao")
    assert r.status_code == 200, r.text
    assert r.json()["reclassificacao_pendente"]["modelo_gestao"] == "ti"
    assert r.json()["classificacao"]["modelo_gestao"] == "fornecedor"


def test_corrigir_com_pedido_pendente_e_409(cliente, csrf, area):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    _pedir(cliente, csrf, a, area)
    assert _corrigir(cliente, csrf, a, "tri0", "triagem").status_code == 409


def test_a_aplicacao_nao_apaga_pedido(sessao):
    pode = sessao.scalar(
        select(func.has_table_privilege("painel_app", "pedido_de_reclassificacao", "DELETE"))
    )
    assert pode is False


# -- revisão ---------------------------------------------------------------------------


def test_pedido_envelhecido_nao_aplica_classificacao_obsoleta(cliente, csrf, area, sessao):
    pai = _ativo(cliente, csrf, area)
    a = _ativo(cliente, csrf, area)
    resp = {"campo": "nao", "dentro": "sim", "pai": pai["id"], "quemDentro": "aegea"}
    p = _pedir(cliente, csrf, a, area, respostas_do_registro=resp).json()
    assert p["reclassificacao_pendente"]["natureza"] == "extensao"
    # O principal vira desenvolvido depois do pedido: a mesma resposta dá outra natureza.
    sessao.get(Ativo, pai["id"]).natureza = "desenvolvida"
    sessao.flush()
    r = _decidir(cliente, _arquitetura(cliente, sessao), p["reclassificacao_pendente"]["id"])
    assert r.status_code == 409, r.text
    assert "mudou desde o pedido" in r.json()["detalhe"]
    assert _ficha(cliente, a)["classificacao"]["natureza"] == "produto_mercado"


def test_correcao_que_vira_pedido_exige_registra_ativo(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    papel = sessao.scalars(select(Papel).where(Papel.codigo == "plataforma")).one()
    papel.registra_ativo = False
    sessao.flush()
    limpar_todos()
    h = apoio.entra_com_papel(cliente, sessao)
    assert _ficha(cliente, a)["permissoes"]["pedir_reclassificacao"] is False
    assert _corrigir(cliente, h, a, "tri0", "triagem").status_code == 403


def test_decidir_fora_do_escopo_e_403(cliente, csrf, area, sessao):
    x = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=x.id)
    p = _pedir(cliente, csrf, a, area).json()["reclassificacao_pendente"]
    h = apoio.entra_com_papel(cliente, sessao, "arquitetura", irrestrito=False)
    assert _ficha(cliente, a)["reclassificacao_pendente"]["pode_decidir"] is False
    assert _decidir(cliente, h, p["id"]).status_code == 403


def test_concluir_fora_do_escopo_e_403(cliente, csrf, area, sessao):
    x = apoio.torre(sessao)
    a = apoio.registrar(
        cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER, torre_id=x.id
    )
    u = apoio.usuario_com_papel(sessao, "arquitetura", irrestrito=False)
    h = apoio.entra(cliente, u)
    assert _ficha(cliente, a)["permissoes"]["concluir_classificacao"] is False
    assert _concluir(cliente, h, a, area).status_code == 403


def test_sem_triagem_nao_inventa_respostas(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    x = sessao.get(Ativo, a["id"])
    x.modelo_gestao = "fornecedor"
    x.gestao_confirmada = True
    sessao.scalars(select(Triagem).where(Triagem.ativo_id == a["id"])).one().vigente = False
    sessao.flush()
    versao = next(
        p["versao"]
        for c in _ficha(cliente, a)["camadas"]
        for p in c["perguntas"]
        if p["id"] == "o2"
    )
    cliente.put(
        f"/api/ativos/{a['id']}/respostas/o2",
        json={"valor": "Equipe interna da Aegea", "nao_sei": False, "versao": versao},
        headers=csrf,
    )
    r = _corrigir(cliente, csrf, a, "gest-o2", "gestao")
    assert r.status_code == 422
    assert "triagem" in r.json()["detalhe"]


def test_o_banco_nao_aceita_decisao_sem_autor(cliente, csrf, area, sessao):
    _a, p = _pedido(cliente, csrf, area)
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            text(
                "update pedido_de_reclassificacao set situacao = 'aprovado', decidido_em = now() "
                "where id = :p"
            ),
            {"p": p["id"]},
        )


# -- dentro de outro sistema -----------------------------------------------------------


def _dentro(principal, quem_dentro="mesmo"):
    return {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": quem_dentro}


def _modulo(cliente, csrf, area, principal, **ajustes):
    ajustes.setdefault("triagem", TRIAGEM)
    return apoio.registrar(
        cliente, csrf, area.id, respostas_do_registro=_dentro(principal), **ajustes
    )


def _desativar(sessao, a):
    sessao.get(Ativo, a["id"]).situacao = "desativado"
    sessao.flush()


def test_pedido_feito_com_o_principal_ativo_ainda_pode_ser_aprovado(cliente, csrf, area, sessao):
    """O principal foi escolhido quando estava em uso: desativá-lo não prende o pedido."""
    principal = _ativo(cliente, csrf, area)
    modulo = _modulo(cliente, csrf, area, principal)
    r = _pedir(cliente, csrf, modulo, area, respostas_do_registro=_dentro(principal))
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    _desativar(sessao, principal)

    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text


def test_pedir_sem_trocar_o_principal_desativado_e_aceito(cliente, csrf, area, sessao):
    principal = _ativo(cliente, csrf, area)
    modulo = _modulo(cliente, csrf, area, principal)
    _desativar(sessao, principal)
    r = _pedir(cliente, csrf, modulo, area, respostas_do_registro=_dentro(principal))
    assert r.status_code == 201, r.text


def test_pedir_para_dentro_de_um_principal_desativado_e_recusado(cliente, csrf, area, sessao):
    principal = _ativo(cliente, csrf, area)
    a = _ativo(cliente, csrf, area)
    _desativar(sessao, principal)
    r = _pedir(cliente, csrf, a, area, respostas_do_registro=_dentro(principal))
    assert r.status_code == 422, r.text
    assert "desativado" in r.json()["detalhe"]


def test_corrigir_divergencia_de_modulo_com_principal_desativado(cliente, csrf, area, sessao):
    """A correção não troca o principal: o bloqueio de principal desativado não vale aqui."""
    principal = _ativo(cliente, csrf, area)
    modulo = _modulo(
        cliente, csrf, area, principal, triagem=["nao", "nao_sei", "nao_sei", "nao_sei"]
    )
    f = _ficha(cliente, modulo)
    r = cliente.patch(
        f"/api/ativos/{modulo['id']}/paisagem",
        json={"versao": f["versao"], "criticidade": "Alta"},
        headers=csrf,
    )
    assert "tri0" in [d["id"] for d in r.json()["divergencias"]]
    _desativar(sessao, principal)
    r = _corrigir(cliente, csrf, modulo, "tri0", "triagem")
    assert r.status_code == 200, r.text


def test_solucao_da_aegea_nao_vira_parte_dela_mesma(cliente, csrf, area):
    """`parte_de` também fecha ciclo: a simulação de parada andaria em círculo."""
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=DESENVOLVIDA)
    r = _pedir(cliente, csrf, a, area, respostas_do_registro=_dentro(a, "aegea"))
    assert r.status_code == 422, r.text
    assert "dentro dele mesmo" in r.json()["detalhe"]


def test_ciclo_pelo_outro_vinculo_do_ancestral_tambem_e_barrado(cliente, csrf, area, sessao):
    """Um ancestral com `pai_id` e `parte_de_id` não esconde o segundo da conferência."""
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=DESENVOLVIDA)
    b = _ativo(cliente, csrf, area)
    c = _ativo(cliente, csrf, area)
    do_b = sessao.get(Ativo, b["id"])
    # O banco aceita os dois vínculos num módulo; a API não cria, mas a carga pode.
    do_b.natureza = "modulo"
    do_b.pai_id = sessao.get(Ativo, c["id"]).id
    do_b.parte_de_id = sessao.get(Ativo, a["id"]).id
    sessao.flush()
    r = _pedir(cliente, csrf, a, area, respostas_do_registro=_dentro(b, "mesmo"))
    assert r.status_code == 422, r.text
    assert "dentro dele mesmo" in r.json()["detalhe"]


def test_quebra_propagada_pela_aprovacao_e_de_quem_aprovou(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import SeloAprovacao, SeloQuebra

    destino = _ativo(cliente, csrf, area, hospedagens=["onprem"])
    a = _ativo(cliente, csrf, area)
    modulo = _modulo(cliente, csrf, area, a)
    do_modulo = sessao.get(Ativo, modulo["id"])
    sessao.add(
        SeloAprovacao(
            ativo_id=do_modulo.id,
            profundidade=do_modulo.profundidade,
            aprovado_por=do_modulo.criado_por,
            papel_do_aprovador="responsável técnico",
        )
    )
    sessao.flush()
    r = _pedir(cliente, csrf, a, area, respostas_do_registro=_dentro(destino))
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["hospedagens"] == ["onprem"]

    sessao.flush()
    pedido = sessao.get(PedidoDeReclassificacao, pid)
    autores = set(sessao.scalars(select(SeloQuebra.por).where(SeloQuebra.ativo_id == do_modulo.id)))
    assert autores == {pedido.decidido_por}


# -- revisão do Codex do PR 4 do refinamento de campos ---------------------------------

ANTIGAS_SIM = {"po": "sim", "backlog": "sim", "metrica": "sim"}
COMPONENTE = {"campo": "nao", "dentro": "nao", "uso": "b"}


def test_pedido_gravado_com_as_tres_respostas_antigas_ainda_e_aprovado(cliente, csrf, area, sessao):
    a, p = _pedido(cliente, csrf, area)
    x = sessao.get(PedidoDeReclassificacao, p["id"])
    x.respostas_do_registro = {**DESENVOLVIDA, "produto": ANTIGAS_SIM}
    sessao.flush()
    r = _decidir(cliente, _arquitetura(cliente, sessao), p["id"])
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["produto_digital"] is True


def test_correcao_de_divergencia_em_ativo_com_as_tres_respostas_antigas(
    cliente, csrf, area, sessao
):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    # Como a migration 0021 deixa: as antigas ficam, a nova é acrescentada.
    ativo.respostas_do_registro = {**MERCADO, "produto": {**ANTIGAS_SIM, "produto": "sim"}}
    sessao.flush()
    r = _corrigir(cliente, csrf, a, "tri0", "triagem")
    assert r.status_code in (200, 201), r.text


def test_concluir_como_componente_liga_os_sistemas_que_o_usam(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import Dependencia

    a = _na_fila(cliente, csrf, area)
    usuario = _ativo(cliente, csrf, area)
    corpo = _corpo(area, respostas_do_registro=COMPONENTE, areas=[], produto={})
    corpo.pop("justificativa")
    corpo.pop("modelo_gestao")
    corpo["sistemas_que_usam"] = [usuario["id"]]
    r = cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["modelo_gestao"] == "ti"
    destinos = sessao.scalars(
        select(Dependencia.destino_id).where(Dependencia.origem_id == a["id"])
    ).all()
    assert [str(d) for d in destinos] == [usuario["id"]]


def test_pedido_nao_leva_sistemas_que_usam(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    outro = _ativo(cliente, csrf, area)
    r = _pedir(
        cliente,
        csrf,
        a,
        area,
        respostas_do_registro=COMPONENTE,
        areas=[],
        sistemas_que_usam=[outro["id"]],
    )
    assert r.status_code == 422


def test_reclassificar_para_basica_com_criticidade_alta_fica_intermediaria(
    cliente, csrf, area, sessao
):
    """Revisão do Codex do PR 5: a criticidade Alta pede no mínimo a Intermediária (§6.2)."""
    a = _ativo(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).criticidade = "Alta"
    sessao.flush()
    r = _pedir(cliente, csrf, a, area, triagem=["nao", "nao", "nao", "nao"])
    assert r.status_code == 201, r.text
    p = r.json()["reclassificacao_pendente"]
    f = _decidir(cliente, _arquitetura(cliente, sessao), p["id"]).json()
    assert f["classificacao"]["profundidade"] == "intermediaria"


def test_c1_quem_nao_decide_ve_so_os_proprios_pedidos(cliente, csrf, area, sessao):
    """Revisão do Codex: a caixa da Arquitetura não sai pela API para quem só lê."""
    _, p = _pedido(cliente, csrf, area)
    leitura = apoio.entra_com_papel(cliente, sessao, "leitura")
    assert leitura
    lista = cliente.get("/api/reclassificacoes", params={"situacao": "pendente"}).json()
    ids = {x["id"] for x in lista}
    assert p["id"] not in ids