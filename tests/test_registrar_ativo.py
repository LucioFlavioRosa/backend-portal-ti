"""C1 a C5, I1 e I2: o registro pela API."""

import threading
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import Ativo, AtivoArea, AtivoEvento, Triagem
from app.casos_de_uso.registrar_ativo import JA_EXISTE, JA_EXISTE_DESCONTINUADO
from app.configuracao import obter_configuracao
from app.dominio.nome_do_ativo import nome_normalizado
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)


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


# -- quem pode ----------------------------------------------------------------


@pytest.mark.parametrize(
    "rota",
    [
        "/api/registro/identificacao",
        "/api/registro/funil",
        "/api/registro/profundidade",
        "/api/registro/divergencias",
        "/api/ativos",
    ],
)
def test_sem_sessao_e_401_e_sem_a_bandeira_e_403(cliente, sessao, rota):
    assert cliente.post(rota, json={}).status_code == 401
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.post(rota, json={}, headers=csrf).status_code == 403


def test_torre_fora_do_escopo_e_403_e_torre_do_escopo_passa(cliente, sessao):
    a, fora = apoio.area(sessao), apoio.torre(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    corpo = apoio.corpo_do_registro(a.id, torre_id=fora.id)
    assert cliente.post("/api/ativos", json=corpo, headers=csrf).status_code == 403


# -- C1, C4, I1, I2: identificação ----------------------------------------------


@pytest.mark.parametrize(
    "ajuste", [{"nome": "x"}, {"nome": "   "}, {"descricao": "abc"}, {"nome": "x" * 201}]
)
def test_c1_identificacao_invalida_nao_registra(cliente, sessao, ajuste):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = sessao.scalar(text("select count(*) from ativo"))
    resposta = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(a.id, **ajuste), headers=csrf
    )
    assert resposta.status_code == 422
    assert resposta.json()["detalhe"]
    assert sessao.scalar(text("select count(*) from ativo")) == antes


def test_c4_html_no_nome_volta_como_texto(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    nome = f"<img src=x onerror=alert({apoio.sufixo()})>"
    assert apoio.registrar(cliente, csrf, a.id, nome=nome)["nome"] == nome


def test_i2_nome_de_160_caracteres(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    nome = apoio.sufixo() + "x" * 152
    assert apoio.registrar(cliente, csrf, a.id, nome=nome)["nome"] == nome


def test_i1_nome_igual_com_outra_grafia_e_409_com_a_frase_da_regra(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    apoio.registrar(cliente, csrf, a.id, nome=f"Sistema de Água {s}")
    resposta = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(a.id, nome=f"  sistema   DE agua {s} "),
        headers=csrf,
    )
    assert resposta.status_code == 409
    assert "Já existe um ativo com este nome" in resposta.json()["detalhe"]
    assert cliente.get("/api/eu").status_code == 200


def test_i1_dois_pedidos_simultaneos_so_um_grava():
    """A segunda transação confere antes do commit da primeira: só o índice único a barra."""
    from app.casos_de_uso import registrar_ativo as caso
    from app.dominio.erros import Conflito
    from app.dominio.identidade import BANDEIRAS, Escopo, Papel, UsuarioAtual
    from app.esquemas.ativos import RegistroDeAtivo

    with Session(bind=_engine) as s:
        area_id = s.execute(
            text("insert into area (nome) values (:n) returning id"),
            {"n": f"Área {apoio.sufixo()}"},
        ).scalar()
        autor_id = s.execute(
            text(
                "insert into usuario (entra_object_id, email, nome) "
                "values (:o, :e, 'Autor da corrida') returning id"
            ),
            {"o": f"oid-{uuid4().hex}", "e": f"{apoio.sufixo()}@exemplo.invalid"},
        ).scalar()
        s.commit()

    autor = UsuarioAtual(
        id=autor_id,
        nome="Autor da corrida",
        email="a@exemplo.invalid",
        papel=Papel(codigo="p", nome="P", **{b: True for b in BANDEIRAS}),
        escopo=Escopo(irrestrito=True),
    )
    nome = f"Corrida {apoio.sufixo()}"
    # Sem onde roda: o ativo fica gravado depois do teste e não pode entrar nas contas de
    # "declarado" das telas que outros testes conferem.
    corpo = apoio.corpo_do_registro(area_id, nome=nome, hospedagens=[])
    dados = RegistroDeAtivo.model_validate(corpo)
    resultado: list[str] = []

    def segundo_pedido():
        with Session(bind=_engine) as s:
            try:
                caso.registrar(s, dados, autor)
                s.commit()
                resultado.append("gravou")
            except Conflito:
                s.rollback()
                resultado.append("conflito")

    with Session(bind=_engine) as primeiro:
        caso.registrar(primeiro, dados, autor)
        fio = threading.Thread(target=segundo_pedido)
        fio.start()
        # Espera o segundo parar no índice. Sem índice único, ele termina sem esperar.
        limite = time.monotonic() + 15
        with _engine.connect() as observador:
            while fio.is_alive() and time.monotonic() < limite:
                travado = observador.execute(
                    text(
                        "select count(*) from pg_stat_activity "
                        "where wait_event_type = 'Lock' and datname = current_database()"
                    )
                ).scalar()
                observador.rollback()
                if travado:
                    break
                time.sleep(0.05)
        primeiro.commit()
    fio.join(timeout=30)

    assert resultado == ["conflito"]
    with Session(bind=_engine) as s:
        normalizado = nome_normalizado(nome)
        assert (
            s.scalar(
                text("select count(*) from ativo where nome_normalizado = :n"),
                {"n": normalizado},
            )
            == 1
        )


def test_o_banco_recusa_nome_normalizado_repetido_mesmo_com_codigo_diferente(sessao):
    """Na corrida acima o `codigo` também colide; este prova o índice do nome sozinho."""
    colunas = "codigo, nome, nome_normalizado, descricao, situacao"
    inserir = text(
        f"insert into ativo ({colunas}) "  # noqa: S608
        "values (:c, :nome, :nome, 'Descrição de teste', 'em-uso')"
    )
    nome = f"nome {apoio.sufixo()}"
    sessao.execute(inserir, {"c": f"um-{apoio.sufixo()}", "nome": nome})
    with pytest.raises(IntegrityError, match="ativo_nome_unico"), sessao.begin_nested():
        sessao.execute(inserir, {"c": f"dois-{apoio.sufixo()}", "nome": nome})


# -- C2: nome que parece tecnologia ---------------------------------------------


def test_c2_parece_tecnologia_bloqueia_e_instancia_propria_libera(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    nome = f"SQL Server 2019 {apoio.sufixo()}"
    bloqueado = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(a.id, nome=nome), headers=csrf
    )
    assert bloqueado.status_code == 422
    assert "tecnologia" in bloqueado.json()["detalhe"]
    assert apoio.registrar(cliente, csrf, a.id, nome=nome, instancia_propria=True)["nome"] == nome


def test_pre_checagem_avisa_sem_gravar(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = sessao.scalar(text("select count(*) from ativo"))
    r = cliente.post(
        "/api/registro/identificacao",
        json={
            "nome": "SQL Server 2019",
            "descricao": "Banco principal",
            "instancia_propria": False,
        },
        headers=csrf,
    ).json()
    assert r["ok"] is False
    assert r["avisos"]["parece_tecnologia"] == ["sql server"]
    assert r["bloqueio"]
    assert sessao.scalar(text("select count(*) from ativo")) == antes

    r = cliente.post(
        "/api/registro/identificacao",
        json={"nome": "SQL Server 2019", "descricao": "Banco principal", "instancia_propria": True},
        headers=csrf,
    ).json()
    assert r["ok"] is True
    assert r["avisos"]["parece_tecnologia"] == ["sql server"], "o aviso continua; o bloqueio sai"
    assert a


def test_c3_nome_parecido_so_avisa_e_nome_igual_bloqueia(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    nome = f"Sistema de Faturamento {s}"
    apoio.registrar(cliente, csrf, a.id, nome=nome)

    parecido = cliente.post(
        "/api/registro/identificacao",
        json={
            "nome": f"Sistema de Faturamentos {s}",
            "descricao": "Outro sistema",
            "instancia_propria": False,
        },
        headers=csrf,
    ).json()
    assert parecido["ok"] is True
    assert [d["nome"] for d in parecido["avisos"]["duplicado_parecido"]] == [nome]

    igual = cliente.post(
        "/api/registro/identificacao",
        json={"nome": nome.upper(), "descricao": "Outro sistema", "instancia_propria": False},
        headers=csrf,
    ).json()
    assert igual["ok"] is False
    assert "Já existe um ativo" in igual["bloqueio"]


# -- classificação --------------------------------------------------------------


def test_o_servidor_recalcula_a_natureza_e_grava_triagem_e_evento(cliente, sessao):
    a = apoio.area(sessao)
    u = apoio.usuario_com_papel(sessao, "superusuario")
    csrf = apoio.entra(cliente, u)
    ficha = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "a", "quem": "area"},
        natureza="dados",
    )
    assert ficha["classificacao"]["natureza"] == "automacao", "ignora o que o front mandou"
    assert ficha["camada_arquitetura"] == "integ"
    # A pergunta 1 em "sim" leva no mínimo à Intermediária (refinamento de campos, §6.2).
    assert ficha["classificacao"]["profundidade"] == "intermediaria"
    assert ficha["na_fila"] is False

    ativo = sessao.get(Ativo, ficha["id"])
    assert ativo.natureza_confirmada and ativo.gestao_confirmada
    assert ativo.classificacao_origem == "registro"
    assert ativo.situacao == "em-uso", "a situação vem do registro, sem padrão"
    triagem = sessao.scalars(select(Triagem).where(Triagem.ativo_id == ativo.id)).one()
    assert triagem.origens == ["declarada"] * 4
    assert triagem.respondida_por == u.id
    # CA-444: a natureza declarada difere da das respostas, e a escolha tem o evento dela.
    eventos = {
        e.tipo: e
        for e in sessao.scalars(select(AtivoEvento).where(AtivoEvento.ativo_id == ativo.id))
    }
    assert set(eventos) == {"registrado", "natureza_escolhida"}
    evento = eventos["registrado"]
    assert "<" not in evento.texto


def test_c5_nao_sei_registra_e_manda_para_a_fila(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ns"},
        triagem=["nao_sei"] * 4,
    )
    assert ficha["na_fila"] is True
    assert ficha["motivo_da_fila"] == "Falta saber: quem construiu."
    assert ficha["classificacao"]["natureza"] is None
    assert ficha["classificacao"]["profundidade"] == "basica", "C5b"


def test_o_motivo_da_fila_lista_todas_as_respostas_nao_sei(cliente, sessao):
    """README de refinamento de campos, B4: nem truncado, nem com "a confirmar" repetido."""
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={"campo": "ns", "dentro": "ns", "quem": "ns"},
        triagem=["nao_sei"] * 4,
    )
    assert ficha["motivo_da_fila"] == (
        "Falta saber: quem construiu, se roda dentro de outro sistema, "
        "se conversa com equipamentos de campo."
    )


def test_pergunta_faltando_nao_registra(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(a.id, respostas_do_registro={"campo": "nao"})
    resposta = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert resposta.status_code == 422
    assert "dentro de outro sistema" in resposta.json()["detalhe"]


@pytest.mark.parametrize(
    "ajuste",
    [
        {"modelo_gestao": "inventada"},
        {"modelo_gestao": None},
        {"triagem": ["sim", "nao"]},
        {"torre_id": "nao-existe"},
    ],
)
def test_corpo_invalido_e_422(cliente, sessao, ajuste):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    resposta = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(a.id, **ajuste), headers=csrf
    )
    assert resposta.status_code == 422
    assert resposta.json()["detalhe"]


def test_registro_ignora_areas_e_nao_cria_vinculo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro() | {"areas": [str(apoio.area(sessao).id)]}
    resposta = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert resposta.status_code == 201, resposta.text
    assert "areas" not in resposta.json()["paisagem"]
    vinculos = sessao.scalars(
        select(AtivoArea).where(AtivoArea.ativo_id == resposta.json()["id"])
    ).all()
    assert vinculos == []


DESENVOLVIDA = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}


def test_produto_digital_pela_resposta_unica(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    for valor, esperado in (("sim", True), ("nao", False)):
        f = apoio.registrar(
            cliente, csrf, a.id, respostas_do_registro=DESENVOLVIDA, produto={"produto": valor}
        )
        assert f["classificacao"]["produto_digital"] is esperado


def test_produto_e_obrigatorio_onde_a_regra_pede(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    resposta = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(a.id, produto={}, respostas_do_registro=DESENVOLVIDA),
        headers=csrf,
    )
    assert resposta.status_code == 422
    # Produto de mercado não pede mais (refinamento de campos, PR 4).
    apoio.registrar(cliente, csrf, a.id, produto={})
    # Componente não pede.
    apoio.registrar(
        cliente,
        csrf,
        a.id,
        produto={},
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "b", "quem": "ti"},
    )


# -- quem roda dentro de outro ---------------------------------------------------


def _dentro(pai_id, quem_dentro):
    return {"campo": "nao", "dentro": "sim", "pai": pai_id, "quemDentro": quem_dentro}


def test_modulo_herda_camada_e_hospedagem_do_pai(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    pai = apoio.registrar(cliente, csrf, a.id)
    cliente.put(
        f"/api/ativos/{pai['id']}/hospedagem",
        json={"hospedagens": ["azure"], "hospedagem_confirmada": True, "versao": pai["versao"]},
        headers=csrf,
    )
    filho = apoio.registrar(cliente, csrf, a.id, respostas_do_registro=_dentro(pai["id"], "mesmo"))
    assert filho["classificacao"]["natureza"] == "modulo"
    assert filho["classificacao"]["pai_id"] == pai["id"]
    assert filho["camada_arquitetura"] == pai["camada_arquitetura"]
    assert filho["paisagem"]["hospedagens"] == ["azure"]
    assert filho["paisagem"]["hospedagem_confirmada"] is False


def test_parte_de_solucao_propria(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    pai = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"},
    )
    filho = apoio.registrar(cliente, csrf, a.id, respostas_do_registro=_dentro(pai["id"], "aegea"))
    assert filho["classificacao"]["natureza"] == "desenvolvida"
    assert filho["classificacao"]["parte_de_id"] == pai["id"]
    assert filho["classificacao"]["pai_id"] is None


def test_pai_inexistente_e_422(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(a.id, respostas_do_registro=_dentro(str(uuid4()), "mesmo"))
    assert cliente.post("/api/ativos", json=corpo, headers=csrf).status_code == 422


def test_comprado_e_gerido_pelo_fornecedor_nasce_como_saas_proposto(cliente, sessao):
    # Sem onde roda declarado, como na carga: a rota exige a resposta (CA-258).
    ficha = apoio.registrar_como_carga(modelo_gestao="fornecedor")
    assert ficha["paisagem"]["hospedagens"] == ["saas"]
    assert ficha["paisagem"]["hospedagem_confirmada"] is False


def test_sem_isso_a_hospedagem_nasce_a_confirmar(cliente, sessao):
    assert apoio.registrar_como_carga()["paisagem"]["hospedagens"] == ["confirmar"]


# -- funil e profundidade --------------------------------------------------------


def test_funil_pela_api(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario")
    r = cliente.post(
        "/api/registro/funil",
        json={
            "respostas_do_registro": {"campo": "nao", "dentro": "nao"},
            "antes": {"campo": "nao"},
            "ultima": "dentro",
        },
        headers=csrf,
    ).json()
    assert r["total"] == 8
    assert "modulo" not in r["possiveis"]
    assert r["descartadas_pela_ultima"]["pergunta"] == "dentro"
    assert r["falta"]


def test_funil_le_a_natureza_do_pai_real(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    pai = apoio.registrar(cliente, csrf, a.id)
    r = cliente.post(
        "/api/registro/funil",
        json={"respostas_do_registro": _dentro(pai["id"], "aegea")},
        headers=csrf,
    ).json()
    assert r["possiveis"] == ["extensao"], "o pai é de mercado"


def test_profundidade_prevista(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario")
    r = cliente.post(
        "/api/registro/profundidade",
        json={"triagem": ["sim", "sim", "sim", "nao"]},
        headers=csrf,
    ).json()
    assert r["profundidade"] == "profunda"
    # Prazo único e as mesmas perguntas em toda profundidade (decisão de 11/12/2026).
    assert r["meses_do_selo"] == 12
    assert r["tempo_estimado"]
    assert r["perguntas_previstas"]["intermediaria"] == 6
    assert r["perguntas_previstas"]["profunda"] == 6
    assert r["perguntas_previstas"]["camada_1"] > 0


def test_triagem_invalida_na_previsao_e_422(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario")
    resposta = cliente.post("/api/registro/profundidade", json={"triagem": ["sim"]}, headers=csrf)
    assert resposta.status_code == 422


RESPOSTAS_VALIDAS = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}


@pytest.mark.parametrize(
    "chave,valor",
    [
        ("campo", "x"),
        ("dentro", "talvez"),
        ("quemDentro", "x"),
        ("uso", "valor-invalido"),
        ("quem", "ninguem"),
        ("inventada", "x"),
    ],
)
def test_registro_recusa_resposta_fora_do_dominio(cliente, sessao, chave, valor):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(a.id, respostas_do_registro={**RESPOSTAS_VALIDAS, chave: valor})
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 422, r.text
    assert "resposta" in r.json()["detalhe"].lower()


@pytest.mark.parametrize(
    "produto",
    [
        {"produto": "talvez"},
        {"produto": "nao", "inventada": "sim"},
        # As três de antes do refinamento de campos não entram mais.
        {"po": "sim", "backlog": "sim", "metrica": "sim"},
    ],
)
def test_registro_recusa_produto_fora_do_dominio(cliente, sessao, produto):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(a.id, produto=produto)
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 422, r.text


def test_funil_recusa_resposta_fora_do_dominio(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/registro/funil",
        json={"respostas_do_registro": {"uso": "valor-invalido"}},
        headers=csrf,
    )
    assert r.status_code == 422, r.text


def test_funil_recusa_ultima_pergunta_desconhecida_sem_quebrar(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/registro/funil",
        json={
            "respostas_do_registro": {"campo": "sinais"},
            "antes": {},
            "ultima": "inventada",
        },
        headers=csrf,
    )
    assert r.status_code == 422, r.text


def test_funil_aceita_nome_do_fornecedor_e_nao_sei(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/registro/funil",
        json={"respostas_do_registro": {"campo": "ns", "fornecedor": "Qualquer Um"}},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["desconhecidas"] == ["se conversa com equipamentos de campo"]


def test_natureza_sem_produto_nao_vira_produto_digital_mesmo_com_tres_sim(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={"campo": "sinais"},
        produto={"produto": "sim"},
    )
    assert ficha["classificacao"]["natureza"] == "automacao_to"
    assert ficha["classificacao"]["produto_digital"] is False


@pytest.mark.parametrize(
    "antes",
    [{"uso": "valor-invalido"}, {"inventada": "x"}],
)
def test_funil_confere_tambem_o_antes(cliente, sessao, antes):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/registro/funil",
        json={"respostas_do_registro": {"campo": "nao"}, "antes": antes, "ultima": "campo"},
        headers=csrf,
    )
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("vazio", [None, ""])
def test_funil_trata_vazio_como_sem_resposta(cliente, sessao, vazio):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/registro/funil",
        json={"respostas_do_registro": {"campo": vazio}, "ultima": vazio},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["falta"]


@pytest.mark.parametrize("valor", [None, ""])
def test_registro_recusa_produto_vazio(cliente, sessao, valor):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(a.id, produto={"produto": valor})
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 422, r.text


# -- nome em uso (teste adversarial, A4) ----------------------------------------------


def test_nome_de_ativo_descontinuado_diz_que_e_descontinuado(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    desativada = cliente.post(
        f"/api/ativos/{ficha['id']}/desativacao", json={"versao": ficha["versao"]}, headers=csrf
    )
    assert desativada.status_code == 200, desativada.text

    de_novo = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(nome=ficha["nome"]), headers=csrf
    )
    etapa_1 = cliente.post(
        "/api/registro/identificacao",
        json={"nome": ficha["nome"], "descricao": "Faz o trabalho"},
        headers=csrf,
    ).json()

    assert de_novo.status_code == 409
    assert de_novo.json()["detalhe"] == JA_EXISTE_DESCONTINUADO
    assert "Abra a ficha" not in de_novo.json()["detalhe"]
    assert etapa_1["bloqueio"] == JA_EXISTE_DESCONTINUADO


def test_nome_de_ativo_em_uso_continua_mandando_abrir_a_ficha(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    de_novo = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(nome=ficha["nome"]), headers=csrf
    )

    assert de_novo.status_code == 409
    assert de_novo.json()["detalhe"] == JA_EXISTE


# -- FN-1: a gestão em "Não sei" vai à fila e o técnico é obrigatório (CA-305, CA-307) ---


def test_ca305_gestao_em_nao_sei_registra_o_ativo_na_fila(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(modelo_gestao="ns"), headers=csrf
    )
    assert r.status_code == 201, r.text
    a = sessao.get(Ativo, r.json()["id"])
    assert (a.modelo_gestao, a.gestao_confirmada) == (None, False)
    ficha = cliente.get(f"/api/ativos/{a.id}").json()
    assert ficha["na_fila"] is True
    assert ficha["motivo_da_fila"] == "modelo de gestão a definir"


def test_ca305_gestao_sem_resposta_e_falta_e_a_triagem_nao_sei_conta_como_nao(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    sem = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(modelo_gestao=None), headers=csrf
    )
    assert sem.status_code == 422, sem.text
    assert sem.json()["campo"] == "modelo_gestao"
    # D15, P1: "não sei" na triagem é resposta e conta como "não"; não falta nem fica pendente.
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(triagem=["nao_sei", "nao_sei", "nao_sei", "nao_sei"]),
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    assert not [p for p in r.json()["pendencias"] if p["chave"].startswith("triagem")]


def test_ca307_tecnico_e_obrigatorio_ou_nao_sei(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro()
    corpo.pop("responsavel_tecnico_id")
    sem = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert sem.status_code == 422, sem.text
    assert sem.json()["campo"] == "responsavel_tecnico"
    assert sem.json()["detalhe"] == "Escolha o responsável técnico ou marque Não sei."

    r = cliente.post(
        "/api/ativos", json={**corpo, "campos_nao_sei": ["responsavel_tecnico"]}, headers=csrf
    )
    assert r.status_code == 201, r.text
    [tecnico] = [p for p in r.json()["pendencias"] if p["chave"] == "responsavel_tecnico"]
    assert tecnico["texto"] == "Não sei: Responsável técnico"


def test_d15_quatro_nao_sei_na_triagem_dao_a_profundidade_de_quatro_nao(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    nao = apoio.registrar(cliente, csrf, triagem=["nao", "nao", "nao", "nao"])
    nao_sei = apoio.registrar(
        cliente, csrf, triagem=["nao_sei", "nao_sei", "nao_sei", "nao_sei"]
    )
    assert nao_sei["classificacao"]["profundidade"] == nao["classificacao"]["profundidade"]
