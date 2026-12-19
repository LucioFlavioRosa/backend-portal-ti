"""§9 e §10 pela API: concluir a fila, reclassificar na hora e os pedidos antigos arquivados."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import Ativo, PedidoDeReclassificacao, Triagem
from app.configuracao import obter_configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

MIGRATION_0038 = Path(__file__).parents[1] / "app/banco/migrations/0038_reclassificacao_direta.sql"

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
        "produto": PRODUTO,
        "triagem": ["sim", "sim", "sim", "nao_sei"],
        "justificativa": JUSTIFICATIVA,
        **ajustes,
    }


def _reclassificar(cliente, csrf, a, area, **ajustes):
    return cliente.post(
        f"/api/ativos/{a['id']}/reclassificacoes", json=_corpo(area, **ajustes), headers=csrf
    )


def _arquitetura(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao, "comum")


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
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _concluir(cliente, h, a, area).status_code == 403


# -- reclassificar ---------------------------------------------------------------------


def test_reclassificar_vale_na_hora_e_aplica_tudo(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sessao.get(Ativo, a["id"]).gestao_confirmada = False
    sessao.flush()
    r = _reclassificar(cliente, csrf, a, area)
    assert r.status_code == 201, r.text
    f = r.json()
    c = f["classificacao"]
    assert c["natureza"] == "desenvolvida"
    assert c["modelo_gestao"] == "ti"
    assert c["gestao_confirmada"] is True
    assert c["profundidade"] == "profunda"
    assert c["origem"] == "reclassificada"
    assert "areas" not in f["paisagem"]
    assert f["triagem"]["respostas"] == ["sim", "sim", "sim", "nao_sei"]
    assert f["triagem"]["origens"] == ["declarada"] * 4
    assert f["reclassificacao_pendente"] is None
    n = sessao.scalar(select(func.count()).select_from(PedidoDeReclassificacao))
    assert n == 0, "a reclassificação não grava mais pedido"


def test_o_historico_guarda_quem_quando_antes_e_depois(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    _reclassificar(cliente, csrf, a, area)
    itens = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    [evento] = [i for i in itens if i["tipo"] == "reclassificacao_feita"]
    assert evento["texto"].startswith("Reclassificação feita por Pessoa de Teste: ")
    assert "Produto de mercado" in evento["texto"] and "→" in evento["texto"]
    assert evento["ocorrido_em"]
    [natureza] = [i for i in itens if i.get("campo") == "natureza"]
    assert natureza["valor_anterior"] == "produto_mercado"
    assert natureza["valor_novo"] == "desenvolvida"
    assert natureza["por"] == "Pessoa de Teste"
    assert natureza["ocorrido_em"]


def test_a_justificativa_e_opcional_e_vai_para_o_historico(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import AtivoEvento

    a = _ativo(cliente, csrf, area)
    assert _reclassificar(cliente, csrf, a, area, justificativa="").status_code == 201
    b = _ativo(cliente, csrf, area)
    sem_campo = _corpo(area)
    sem_campo.pop("justificativa")
    r = cliente.post(f"/api/ativos/{b['id']}/reclassificacoes", json=sem_campo, headers=csrf)
    assert r.status_code == 201, r.text
    c = _ativo(cliente, csrf, area)
    _reclassificar(cliente, csrf, c, area)
    dados = {
        x["id"]: sessao.scalars(
            select(AtivoEvento.dados).where(
                AtivoEvento.ativo_id == x["id"], AtivoEvento.tipo == "reclassificacao_feita"
            )
        ).one()
        for x in (a, b, c)
    }
    assert dados[a["id"]] == {} and dados[b["id"]] == {}
    assert dados[c["id"]] == {"justificativa": JUSTIFICATIVA}


def test_reclassificar_de_novo_logo_em_seguida(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    assert _reclassificar(cliente, csrf, a, area).status_code == 201
    r = _reclassificar(cliente, csrf, a, area, respostas_do_registro=MERCADO)
    assert r.status_code == 201, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"


def test_na_fila_conclui_em_vez_de_reclassificar(cliente, csrf, area):
    r = _reclassificar(cliente, csrf, _na_fila(cliente, csrf, area), area)
    assert r.status_code == 409
    assert "conclua a classificação" in r.json()["detalhe"]


def test_nao_pode_ficar_dentro_dele_mesmo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    resp = {"campo": "nao", "dentro": "sim", "pai": a["id"], "quemDentro": "mesmo"}
    r = _reclassificar(cliente, csrf, a, area, respostas_do_registro=resp)
    assert r.status_code == 422
    assert "dentro dele mesmo" in r.json()["detalhe"]


def test_nao_pode_criar_ciclo_de_modulos(cliente, csrf, area):
    pai = _ativo(cliente, csrf, area)
    resp = {"campo": "nao", "dentro": "sim", "pai": pai["id"], "quemDentro": "mesmo"}
    filho = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=resp)
    volta = {"campo": "nao", "dentro": "sim", "pai": filho["id"], "quemDentro": "mesmo"}
    assert _reclassificar(cliente, csrf, pai, area, respostas_do_registro=volta).status_code == 422


def test_f9_paisagem_continua_recusando_a_classificacao(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "natureza": "desenvolvida"},
        headers=csrf,
    )
    assert r.status_code == 422
    assert "reclassificação" in r.json()["detalhe"]


def test_reclassificar_pede_a_bandeira_e_a_edicao(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _reclassificar(cliente, h, a, area).status_code == 403
    h = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    assert _reclassificar(cliente, h, a, area).status_code == 403
    assert _ficha(cliente, a)["classificacao"]["natureza"] == "produto_mercado"


def test_reclassificar_quebra_o_selo_e_libera_aprovar_de_novo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    apoio.deixar_aprovavel(cliente, a["id"])
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    f = _reclassificar(cliente, csrf, a, area).json()
    assert f["selo"]["estado"] == "verificar"
    assert "Classificação alterada" in f["selo"]["motivos"][0]
    # A profundidade nova não muda o que se pergunta (decisão de 11/12/2026): o que já estava
    # respondido continua valendo, e o selo pode ser aprovado de novo sem resposta nova.
    assert f["selo"]["bloqueio"] is None


def test_a_decisao_responde_que_nao_ha_mais_aprovacao(cliente, csrf, sessao):
    """A rota da decisão saiu: o front antigo recebe 404 ou 405, sem aplicar nada."""
    r = cliente.post(
        "/api/reclassificacoes/00000000-0000-4000-8000-000000000000/decisao",
        json={"aprovar": True},
        headers=_arquitetura(cliente, sessao),
    )
    assert r.status_code in (404, 405)


def test_caixa_filtra_por_situacao_e_aceita_arquivado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _pedido_antigo(sessao, a, situacao="arquivado")

    def ids(situacao):
        r = cliente.get("/api/reclassificacoes", params={"situacao": situacao})
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()]

    assert str(p.id) in ids("arquivado")
    assert str(p.id) not in ids("pendente")
    assert cliente.get("/api/reclassificacoes", params={"situacao": "x"}).status_code == 422


def test_permissoes_na_ficha(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _ficha(cliente, a)["permissoes"]
    assert p["pedir_reclassificacao"] is True
    assert p["concluir_classificacao"] is True
    apoio.entra_com_papel(cliente, sessao, "comum")
    p = _ficha(cliente, a)["permissoes"]
    assert p["pedir_reclassificacao"] is False
    assert p["concluir_classificacao"] is False


# -- pedidos de antes, arquivados pela migration 0038 ----------------------------------


def _pedido_antigo(sessao, a, *, situacao="pendente"):
    """Um pedido como os gravados antes da reclassificação direta."""
    x = sessao.get(Ativo, a["id"])
    p = PedidoDeReclassificacao(
        ativo_id=x.id,
        respostas_do_registro=DESENVOLVIDA,
        natureza="desenvolvida",
        modelo_gestao="ti",
        triagem=["sim", "sim", "sim", "nao_sei"],
        profundidade="profunda",
        areas=[],
        justificativa=JUSTIFICATIVA,
        situacao="pendente",
        pedido_por=x.criado_por,
    )
    sessao.add(p)
    sessao.flush()
    if situacao == "arquivado":
        _arquivar(sessao)
    return p


def _arquivar(sessao):
    sessao.execute(text(MIGRATION_0038.read_text(encoding="utf-8")))
    sessao.expire_all()


def test_a_migration_arquiva_o_pendente_sem_aplicar(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _pedido_antigo(sessao, a)
    _arquivar(sessao)
    x = sessao.get(PedidoDeReclassificacao, p.id)
    assert x.situacao == "arquivado"
    assert x.decidido_em is not None and x.decidido_por is None
    assert x.motivo_da_decisao.startswith("Arquivado sem aplicar")
    assert x.justificativa == JUSTIFICATIVA
    f = _ficha(cliente, a)
    assert f["classificacao"]["natureza"] == "produto_mercado"
    assert f["reclassificacao_pendente"] is None
    assert f["selo"]["bloqueio"] is None or "reclassificação" not in f["selo"]["bloqueio"]
    assert any("arquivado sem aplicar" in t for t in _historico(cliente, a))


def test_pendente_gravado_depois_da_migration_nao_bloqueia_nem_aparece(cliente, csrf, area, sessao):
    """Uma instância antiga ainda no ar pode gravar um pendente depois do arquivamento."""
    a = _ativo(cliente, csrf, area)
    _pedido_antigo(sessao, a)
    f = _ficha(cliente, a)
    assert f["reclassificacao_pendente"] is None
    assert f["selo"]["bloqueio"] is None or "reclassificação" not in f["selo"]["bloqueio"]
    assert cliente.get("/api/inicio").json()["numeros"]["reclassificacoes_pendentes"]["n"] == 0
    assert _reclassificar(cliente, csrf, a, area).status_code == 201


def test_a_migration_rodada_de_novo_nao_repete_nada(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import AtivoEvento

    a = _ativo(cliente, csrf, area)
    _pedido_antigo(sessao, a, situacao="arquivado")
    _arquivar(sessao)
    n = sessao.scalar(
        select(func.count())
        .select_from(AtivoEvento)
        .where(AtivoEvento.ativo_id == a["id"], AtivoEvento.tipo == "reclassificacao_arquivada")
    )
    assert n == 1


def test_a_migration_nao_mexe_no_aprovado_nem_no_recusado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _pedido_antigo(sessao, a)
    p.situacao = "recusado"
    p.decidido_por = p.pedido_por
    p.decidido_em = func.now()
    sessao.flush()
    _arquivar(sessao)
    assert sessao.get(PedidoDeReclassificacao, p.id).situacao == "recusado"


def test_o_banco_nao_aceita_decisao_sem_autor(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _pedido_antigo(sessao, a)
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            text(
                "update pedido_de_reclassificacao set situacao = 'aprovado', decidido_em = now() "
                "where id = :p"
            ),
            {"p": p.id},
        )


def test_o_banco_nao_aceita_arquivado_com_quem_decidiu(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    p = _pedido_antigo(sessao, a)
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            text(
                "update pedido_de_reclassificacao set situacao = 'arquivado', "
                "decidido_em = now(), decidido_por = pedido_por where id = :p"
            ),
            {"p": p.id},
        )


def test_a_aplicacao_nao_apaga_pedido(sessao):
    pode = sessao.scalar(
        select(func.has_table_privilege("painel_app", "pedido_de_reclassificacao", "DELETE"))
    )
    assert pode is False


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


def test_ca447_corrigir_a_triagem_muda_so_aquela_resposta_e_resolve(cliente, csrf, area, sessao):
    """§8.5: um clique muda a resposta apontada, sem perguntar mais nada, e resolve."""
    from app.banco.tabelas_ativos import DivergenciaResolvida

    a = _com_divergencia_de_triagem(cliente, csrf, area)
    antes = _ficha(cliente, a)
    r = _corrigir(cliente, csrf, a, "tri0", "triagem")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["triagem"]["respostas"] == ["sim", *antes["triagem"]["respostas"][1:]]
    assert f["classificacao"]["natureza"] == antes["classificacao"]["natureza"]
    assert f["reclassificacao_pendente"] is None
    assert _divergencia(f, "tri0") is None
    via = sessao.scalars(
        select(DivergenciaResolvida.via).where(DivergenciaResolvida.ativo_id == a["id"])
    ).all()
    assert via == ["correcao"]
    historico = _historico(cliente, a)
    assert any(t.startswith("Reclassificação feita por") for t in historico)
    assert any(t.startswith("Divergência corrigida") for t in historico), historico


def test_divergencia_nao_aguarda_reclassificacao(cliente, csrf, area):
    f = _ficha(cliente, _com_divergencia_de_triagem(cliente, csrf, area))
    assert _divergencia(f, "tri0")["aguardando_reclassificacao"] is False


def test_ca447_a_opcao_de_triagem_diz_o_que_muda(cliente, csrf, area):
    f = _ficha(cliente, _com_divergencia_de_triagem(cliente, csrf, area))
    opcoes = _divergencia(f, "tri0")["opcoes_de_correcao"]
    assert [(o["tipo"], o["rotulo"]) for o in opcoes] == [
        ("triagem", "Mudar a resposta da pergunta 1 da triagem para Sim"),
        ("campo", "Corrigir criticidade para Média"),
    ]


def test_ca447_corrigir_a_gestao_muda_direto_para_a_indicada(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    antes = _ficha(cliente, a)
    triagens = sessao.scalar(
        select(func.count()).select_from(Triagem).where(Triagem.ativo_id == a["id"])
    )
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
    opcoes = _divergencia(r.json(), "gest-o2")["opcoes_de_correcao"]
    assert [o["tipo"] for o in opcoes] == ["resposta", "gestao"]
    r = _corrigir(cliente, csrf, a, "gest-o2", "gestao")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["classificacao"]["modelo_gestao"] == "ti"
    assert f["classificacao"]["natureza"] == antes["classificacao"]["natureza"]
    assert f["triagem"]["respostas"] == antes["triagem"]["respostas"]
    assert "gest-o2" not in [d["id"] for d in f["divergencias"]]
    # A gestão muda sem gravar uma triagem nova.
    assert triagens == sessao.scalar(
        select(func.count()).select_from(Triagem).where(Triagem.ativo_id == a["id"])
    )
    historico = _historico(cliente, a)
    assert any(t.startswith("Divergência corrigida") for t in historico)
    assert any(t.startswith("Reclassificação feita por") for t in historico)
    from app.banco.tabelas_ativos import DivergenciaResolvida

    via = sessao.scalars(
        select(DivergenciaResolvida.via).where(DivergenciaResolvida.ativo_id == a["id"])
    ).all()
    assert via == ["correcao"]


# -- revisão ---------------------------------------------------------------------------


def test_ca447_correcao_da_triagem_e_do_owner_deste_ativo(cliente, csrf, area, sessao):
    a = _com_divergencia_de_triagem(cliente, csrf, area)
    outro = _ativo(cliente, csrf, area)
    limpar_todos()
    h = apoio.entra(cliente, apoio.owner(sessao, outro["id"]))
    assert _ficha(cliente, a)["permissoes"]["pedir_reclassificacao"] is False
    assert _corrigir(cliente, h, a, "tri0", "triagem").status_code == 403
    assert _ficha(cliente, a)["triagem"]["respostas"][0] == "nao"
    h = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _corrigir(cliente, h, a, "tri0", "triagem").status_code == 403
    h = apoio.entra(cliente, apoio.owner(sessao, a["id"]))
    assert _ficha(cliente, a)["permissoes"]["pedir_reclassificacao"] is True
    assert _corrigir(cliente, h, a, "tri0", "triagem").status_code == 200


def test_concluir_fora_do_escopo_e_403(cliente, csrf, area, sessao):
    x = apoio.torre(sessao)
    a = apoio.registrar(
        cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER, torre_id=x.id
    )
    u = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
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
    # CA-447: corrigir a gestão não pede a triagem, e nenhuma triagem é inventada.
    assert r.status_code == 200, r.text
    assert sessao.get(Ativo, a["id"]).modelo_gestao != "fornecedor"
    vigentes = select(Triagem).where(Triagem.ativo_id == a["id"], Triagem.vigente)
    assert sessao.scalars(vigentes).all() == []
    # Sem triagem não há divergência de triagem a corrigir: a opção some, nada é gravado.
    assert cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": _ficha(cliente, a)["versao"], "criticidade": "Alta"},
        headers=csrf,
    ).status_code == 200
    assert _corrigir(cliente, csrf, a, "tri0", "triagem").status_code == 409
    assert sessao.scalars(vigentes).all() == []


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


def test_reclassificar_sem_trocar_o_principal_desativado_e_aceito(cliente, csrf, area, sessao):
    principal = _ativo(cliente, csrf, area)
    modulo = _modulo(cliente, csrf, area, principal)
    _desativar(sessao, principal)
    r = _reclassificar(cliente, csrf, modulo, area, respostas_do_registro=_dentro(principal))
    assert r.status_code == 201, r.text


def test_reclassificar_para_dentro_de_principal_desativado_e_recusado(cliente, csrf, area, sessao):
    principal = _ativo(cliente, csrf, area)
    a = _ativo(cliente, csrf, area)
    _desativar(sessao, principal)
    r = _reclassificar(cliente, csrf, a, area, respostas_do_registro=_dentro(principal))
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
    r = _reclassificar(cliente, csrf, a, area, respostas_do_registro=_dentro(a, "aegea"))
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
    r = _reclassificar(cliente, csrf, a, area, respostas_do_registro=_dentro(b, "mesmo"))
    assert r.status_code == 422, r.text
    assert "dentro dele mesmo" in r.json()["detalhe"]


def test_quebra_propagada_pela_reclassificacao_e_de_quem_reclassificou(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import SeloAprovacao, SeloQuebra

    destino = _ativo(cliente, csrf, area, hospedagens=["onprem"])
    # Sem onde roda declarado: a reclassificação o herda do principal.
    a = apoio.registrar_como_carga(respostas_do_registro=MERCADO, triagem=TRIAGEM)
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
    u = apoio.usuario_com_papel(sessao, "superusuario")
    h = apoio.entra(cliente, u)
    r = _reclassificar(cliente, h, a, area, respostas_do_registro=_dentro(destino))
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["hospedagens"] == ["onprem"]

    sessao.flush()
    autores = set(sessao.scalars(select(SeloQuebra.por).where(SeloQuebra.ativo_id == do_modulo.id)))
    assert autores == {u.id}


# -- revisão do Codex do PR 4 do refinamento de campos ---------------------------------

ANTIGAS_SIM = {"po": "sim", "backlog": "sim", "metrica": "sim"}
COMPONENTE = {"campo": "nao", "dentro": "nao", "uso": "b"}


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
    corpo = _corpo(area, respostas_do_registro=COMPONENTE, produto={})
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
    r = _reclassificar(
        cliente,
        csrf,
        a,
        area,
        respostas_do_registro=COMPONENTE,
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
    r = _reclassificar(cliente, csrf, a, area, triagem=["nao", "nao", "nao", "nao"])
    assert r.status_code == 201, r.text
    assert r.json()["classificacao"]["profundidade"] == "intermediaria"


def test_c1_quem_nao_decide_ve_so_os_proprios_pedidos(cliente, csrf, area, sessao):
    """Revisão do Codex: a caixa da Arquitetura não sai pela API para quem só lê."""
    a = _ativo(cliente, csrf, area)
    p = {"id": str(_pedido_antigo(sessao, a).id)}
    leitura = apoio.entra_com_papel(cliente, sessao, "comum")
    assert leitura
    lista = cliente.get("/api/reclassificacoes", params={"situacao": "pendente"}).json()
    ids = {x["id"] for x in lista}
    assert p["id"] not in ids
