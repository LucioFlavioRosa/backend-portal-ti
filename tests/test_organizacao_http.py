"""Organização e vocabulário pela API: quem pode, duplicado, versão e busca."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.provisionar_usuario import provisionar
from app.configuracao import obter_configuracao
from app.seguranca import sessao_assinada
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests.test_acesso_http import SEGREDO, configuracao_real
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)


@pytest.fixture
def sessao():
    conexao = _engine.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False, join_transaction_mode="create_savepoint")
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


def _pessoa_com_papel(sessao, codigo: str | None) -> Usuario:
    papel = sessao.scalars(select(Papel).where(Papel.codigo == codigo)).first() if codigo else None
    registro = Usuario(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"{uuid4().hex[:10]}@exemplo.invalid",
        nome="Pessoa de Teste",
        papel_id=papel.id if papel else None,
        acesso_irrestrito=bool(papel),
    )
    sessao.add(registro)
    sessao.flush()
    return registro


def _entra(cliente, sessao, codigo: str | None = "plataforma") -> dict[str, str]:
    registro = _pessoa_com_papel(sessao, codigo)
    cookie = sessao_assinada.assinar(sessao_assinada.nova_sessao(registro.id), SEGREDO)
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, cookie)
    return {"X-CSRF-Token": sessao_assinada.ler(cookie, SEGREDO).csrf}


def _sufixo() -> str:
    return uuid4().hex[:8]


def _torre(cliente, csrf, nome: str | None = None) -> dict:
    resposta = cliente.post(
        "/api/organizacao/torres",
        json={"nome": nome or f"Torre {_sufixo()}", "lider": "Pessoa Líder"},
        headers=csrf,
    )
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


# -- quem pode ----------------------------------------------------------------

LEITURAS = ["/api/dicionarios", "/api/perguntas", "/api/organizacao", "/api/pessoas"]
ESCRITAS = [
    ("post", "/api/organizacao/torres"),
    ("put", "/api/organizacao/torres/x"),
    ("post", "/api/organizacao/n2"),
    ("put", "/api/organizacao/n2/x"),
    ("post", "/api/organizacao/areas"),
    ("put", f"/api/organizacao/areas/{uuid4()}"),
    ("post", "/api/organizacao/pessoas"),
    ("put", f"/api/organizacao/pessoas/{uuid4()}"),
]


@pytest.mark.parametrize("rota", LEITURAS)
def test_leitura_exige_sessao(cliente, rota):
    assert cliente.get(rota).status_code == 401


@pytest.mark.parametrize("rota", LEITURAS)
def test_quem_le_o_inventario_le(cliente, sessao, rota):
    _entra(cliente, sessao, "leitura")
    assert cliente.get(rota).status_code == 200


@pytest.mark.parametrize(("metodo", "rota"), ESCRITAS)
def test_escrita_exige_sessao(cliente, metodo, rota):
    assert getattr(cliente, metodo)(rota, json={}).status_code == 401


@pytest.mark.parametrize(("metodo", "rota"), ESCRITAS)
@pytest.mark.parametrize("papel", ["leitura", "gestor_torre", "arquitetura"])
def test_so_quem_administra_dicionarios_escreve(cliente, sessao, papel, metodo, rota):
    csrf = _entra(cliente, sessao, papel)
    assert getattr(cliente, metodo)(rota, json={}, headers=csrf).status_code == 403


def test_escrita_sem_token_de_csrf_e_recusada(cliente, sessao):
    _entra(cliente, sessao)
    resposta = cliente.post("/api/organizacao/torres", json={"nome": "Torre sem token"})
    assert resposta.status_code == 403


# -- vocabulário --------------------------------------------------------------


def test_dicionarios_vem_todos_numa_chamada(cliente, sessao):
    _entra(cliente, sessao, "leitura")
    corpo = cliente.get("/api/dicionarios").json()
    assert {
        "naturezas", "gestoes", "camadas", "hospedagens", "situacoes", "criticidades",
        "tolerancias", "profundidades", "tipos_de_tecnologia", "radar", "glossario",
    } == set(corpo)
    assert len(corpo["naturezas"]) == 8
    assert corpo["criticidades"][0]["descricao"]
    assert {p["codigo"]: p["meses_do_selo"] for p in corpo["profundidades"]} == {
        "basica": 12, "intermediaria": 12, "profunda": 6,
    }
    assert corpo["tolerancias"][1] == {
        "codigo": "Até 1 h", "rotulo": "Até 1 h", "descricao": None, "horas": 1,
    }
    assert corpo["glossario"][0].keys() == {"grupo", "termo", "definicao"}


def test_perguntas_trazem_camada_nivel_dispensa_e_variante(cliente, sessao):
    _entra(cliente, sessao, "leitura")
    perguntas = {p["id"]: p for p in cliente.get("/api/perguntas").json()}
    # Quem só lê não recebe as retiradas nem as restritas (refinamento de campos, PR 2). A t1
    # voltou para a ficha na 0026 (ajustes pós-teste, B1).
    assert len(perguntas) == 33
    assert "t1" in perguntas and "t2" not in perguntas
    assert not perguntas.keys() & {"a1", "m1", "i3"}
    i5 = perguntas["i5"]
    assert i5["camada"] == 4
    assert i5["nivel"] in {"intermediaria", "profunda"}
    assert {v["codigo"] for v in i5["variantes"]} == {"fornecedor", "isolada"}
    # O módulo saiu na 0035: ele responde o contrato, e o vazio vale o do sistema principal.
    assert {(d["por"], d["codigo"]) for d in perguntas["o3"]["dispensas"]} == {
        ("natureza", "dados"),
        ("quem", "ti"),
        ("quem", "area"),
        ("quem", "livre"),
    }
    assert {"por": "natureza", "codigo": "dados", "motivo": "dados e analytics"} in (
        perguntas["o3"]["dispensas"]
    )
    ordens = [p["ordem"] for p in perguntas.values()]
    assert ordens == sorted(ordens)


# -- organização --------------------------------------------------------------


def test_organizacao_nasce_vazia_e_mostra_o_que_foi_cadastrado(cliente, sessao):
    csrf = _entra(cliente, sessao)
    torre = _torre(cliente, csrf)
    assert torre["id"].startswith("torre-")
    assert (torre["versao"], torre["ativo"], torre["n2"]) == (1, True, [])

    n2 = cliente.post(
        "/api/organizacao/n2",
        json={"torre_id": torre["id"], "nome": "Sustentação", "owner": "Pessoa Dona"},
        headers=csrf,
    )
    assert n2.status_code == 201, n2.text

    area = cliente.post(
        "/api/organizacao/areas", json={"nome": f"Área {_sufixo()}", "sinonimos": ["  a  ", ""]},
        headers=csrf,
    )
    assert area.status_code == 201, area.text
    assert area.json()["sinonimos"] == ["a"]

    corpo = cliente.get("/api/organizacao").json()
    achada = next(t for t in corpo["torres"] if t["id"] == torre["id"])
    assert [n["nome"] for n in achada["n2"]] == ["Sustentação"]
    assert achada["n2"][0]["owner"] == "Pessoa Dona"
    assert area.json()["id"] in {a["id"] for a in corpo["areas"]}


def test_torre_com_nome_igual_e_409(cliente, sessao):
    csrf = _entra(cliente, sessao)
    nome = f"Torre {_sufixo()}"
    _torre(cliente, csrf, nome)
    resposta = cliente.post("/api/organizacao/torres", json={"nome": nome.upper()}, headers=csrf)
    assert resposta.status_code == 409
    assert "detalhe" in resposta.json()


def test_renomear_para_nome_em_uso_e_409_e_a_sessao_segue_viva(cliente, sessao):
    csrf = _entra(cliente, sessao)
    uma, outra = _torre(cliente, csrf), _torre(cliente, csrf)
    resposta = cliente.put(
        f"/api/organizacao/torres/{outra['id']}",
        json={"nome": uma["nome"], "lider": None, "ativo": True, "versao": outra["versao"]},
        headers=csrf,
    )
    assert resposta.status_code == 409
    assert cliente.get("/api/organizacao").status_code == 200


def test_nome_sem_letra_nem_numero_nao_vira_id_vazio(cliente, sessao):
    csrf = _entra(cliente, sessao)
    resposta = cliente.post("/api/organizacao/torres", json={"nome": "!!!"}, headers=csrf)
    assert resposta.status_code == 422
    assert "detalhe" in resposta.json()


def test_nome_curto_e_422_com_detalhe(cliente, sessao):
    csrf = _entra(cliente, sessao)
    resposta = cliente.post("/api/organizacao/torres", json={"nome": " x "}, headers=csrf)
    assert resposta.status_code == 422
    assert resposta.json()["detalhe"]


def test_versao_desatualizada_e_409_e_nao_grava(cliente, sessao):
    csrf = _entra(cliente, sessao)
    torre = _torre(cliente, csrf)
    url = f"/api/organizacao/torres/{torre['id']}"
    corpo = {"nome": "Torre renomeada " + _sufixo(), "lider": "Outra", "ativo": True, "versao": 1}
    atualizada = cliente.put(url, json=corpo, headers=csrf)
    assert atualizada.status_code == 200
    assert atualizada.json()["versao"] == 2
    # Renomear não muda o id: o escopo das pessoas aponta para ele.
    assert atualizada.json()["id"] == torre["id"]

    velha = cliente.put(url, json={**corpo, "lider": "Terceira"}, headers=csrf)
    assert velha.status_code == 409
    atual = next(
        t for t in cliente.get("/api/organizacao").json()["torres"] if t["id"] == torre["id"]
    )
    assert atual["lider"] == "Outra"


def test_torre_inexistente_e_404_sem_eco_do_id(cliente, sessao):
    csrf = _entra(cliente, sessao)
    resposta = cliente.put(
        "/api/organizacao/torres/nao-existe-mesmo",
        json={"nome": "Nome válido", "lider": None, "ativo": True, "versao": 1},
        headers=csrf,
    )
    assert resposta.status_code == 404
    assert "nao-existe-mesmo" not in resposta.text


def test_n2_de_torre_inexistente_e_422(cliente, sessao):
    csrf = _entra(cliente, sessao)
    resposta = cliente.post(
        "/api/organizacao/n2", json={"torre_id": "nao-existe", "nome": "Equipe"}, headers=csrf
    )
    assert resposta.status_code == 422


def test_n2_com_mesmo_nome_vale_em_outra_torre_e_nao_na_mesma(cliente, sessao):
    csrf = _entra(cliente, sessao)
    uma, outra = _torre(cliente, csrf), _torre(cliente, csrf)
    corpo = {"nome": "Sustentação", "owner": None}
    assert cliente.post(
        "/api/organizacao/n2", json={**corpo, "torre_id": uma["id"]}, headers=csrf
    ).status_code == 201
    assert cliente.post(
        "/api/organizacao/n2", json={**corpo, "torre_id": outra["id"]}, headers=csrf
    ).status_code == 201
    assert cliente.post(
        "/api/organizacao/n2", json={**corpo, "torre_id": uma["id"]}, headers=csrf
    ).status_code == 409


def test_area_com_nome_igual_ignorando_maiuscula_e_409(cliente, sessao):
    csrf = _entra(cliente, sessao)
    nome = f"Área {_sufixo()}"
    assert cliente.post(
        "/api/organizacao/areas", json={"nome": nome}, headers=csrf
    ).status_code == 201
    assert cliente.post(
        "/api/organizacao/areas", json={"nome": nome.upper()}, headers=csrf
    ).status_code == 409


# -- pessoas ------------------------------------------------------------------


def test_pessoa_sem_email_e_varias_sem_email_convivem(cliente, sessao):
    csrf = _entra(cliente, sessao)
    for _ in range(2):
        resposta = cliente.post(
            "/api/organizacao/pessoas", json={"nome": "Sem E-mail", "email": ""}, headers=csrf
        )
        assert resposta.status_code == 201, resposta.text
        assert resposta.json()["email"] is None
        assert resposta.json()["tem_acesso"] is False


def test_email_repetido_e_409_e_invalido_e_422(cliente, sessao):
    csrf = _entra(cliente, sessao)
    email = f"{_sufixo()}@exemplo.invalid"
    assert cliente.post(
        "/api/organizacao/pessoas", json={"nome": "Primeira", "email": email}, headers=csrf
    ).status_code == 201
    assert cliente.post(
        "/api/organizacao/pessoas", json={"nome": "Segunda", "email": email.upper()}, headers=csrf
    ).status_code == 409
    assert cliente.post(
        "/api/organizacao/pessoas", json={"nome": "Terceira", "email": "sem-arroba"}, headers=csrf
    ).status_code == 422


def test_busca_por_nome_e_email_sem_curinga_do_usuario(cliente, sessao):
    csrf = _entra(cliente, sessao)
    marca = _sufixo()
    for nome, email in (
        (f"Ana {marca}", None),
        (f"Bruno {marca}", f"bruno.{marca}@exemplo.invalid"),
        (f"Carla 100% {marca}", None),
    ):
        assert cliente.post(
            "/api/organizacao/pessoas", json={"nome": nome, "email": email}, headers=csrf
        ).status_code == 201

    nomes = lambda q: [p["nome"] for p in cliente.get("/api/pessoas", params={"q": q}).json()]  # noqa: E731
    assert nomes(f"ana {marca}") == [f"Ana {marca}"]
    assert nomes(f"bruno.{marca}") == [f"Bruno {marca}"]
    assert nomes(f"100% {marca}") == [f"Carla 100% {marca}"]
    assert nomes(f"%{marca}") == [], "o % digitado é texto, não curinga"


def test_busca_tem_teto_e_ordem(cliente, sessao):
    _entra(cliente, sessao, "leitura")
    marca = _sufixo()
    sessao.add_all(Pessoa(nome=f"Teto {marca} {n:02}") for n in range(51))
    sessao.flush()

    nomes = [p["nome"] for p in cliente.get("/api/pessoas", params={"q": marca}).json()]

    assert nomes == [f"Teto {marca} {n:02}" for n in range(50)]


def test_pessoa_cadastrada_liga_ao_usuario_que_ja_entrou(cliente, sessao):
    csrf = _entra(cliente, sessao)
    usuario = _pessoa_com_papel(sessao, "leitura")
    resposta = cliente.post(
        "/api/organizacao/pessoas",
        json={"nome": "Já Entrou", "email": usuario.email.upper()},
        headers=csrf,
    )
    assert resposta.status_code == 201
    assert resposta.json()["tem_acesso"] is True


def test_quem_entra_depois_liga_a_pessoa_pelo_email(cliente, sessao):
    csrf = _entra(cliente, sessao)
    email = f"{_sufixo()}@exemplo.invalid"
    pessoa = cliente.post(
        "/api/organizacao/pessoas", json={"nome": "Entra Depois", "email": email}, headers=csrf
    ).json()
    assert pessoa["tem_acesso"] is False

    usuario = provisionar(
        sessao, entra_object_id=f"oid-{uuid4().hex}", email=email.upper(), nome="Entra Depois"
    )
    registro = sessao.get(Pessoa, pessoa["id"])
    sessao.refresh(registro)
    assert registro.usuario_id == usuario.id


def test_login_de_quem_ja_existia_liga_a_pessoa_que_ficou_sem_ligacao(sessao):
    """Cadastro e primeiro login concorrentes não se enxergam: o login seguinte conserta."""
    usuario = _pessoa_com_papel(sessao, "leitura")
    pessoa = Pessoa(nome="Ficou Sem Ligação", email=usuario.email)
    sessao.add(pessoa)
    sessao.flush()
    assert pessoa.usuario_id is None

    provisionar(
        sessao, entra_object_id=usuario.entra_object_id, email=usuario.email, nome=usuario.nome
    )

    sessao.refresh(pessoa)
    assert pessoa.usuario_id == usuario.id


def test_eu_devolve_a_pessoa_ligada(cliente, sessao):
    csrf = _entra(cliente, sessao)
    usuario = _pessoa_com_papel(sessao, "leitura")
    pessoa = cliente.post(
        "/api/organizacao/pessoas", json={"nome": "Ligada", "email": usuario.email}, headers=csrf
    ).json()

    cookie = sessao_assinada.assinar(sessao_assinada.nova_sessao(usuario.id), SEGREDO)
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, cookie)
    assert cliente.get("/api/eu").json()["pessoa_id"] == pessoa["id"]


def test_trocar_o_email_desfaz_a_ligacao_antiga(cliente, sessao):
    csrf = _entra(cliente, sessao)
    usuario = _pessoa_com_papel(sessao, "leitura")
    pessoa = cliente.post(
        "/api/organizacao/pessoas", json={"nome": "Troca", "email": usuario.email}, headers=csrf
    ).json()
    resposta = cliente.put(
        f"/api/organizacao/pessoas/{pessoa['id']}",
        json={"nome": "Troca", "email": f"{_sufixo()}@exemplo.invalid", "versao": pessoa["versao"]},
        headers=csrf,
    )
    assert resposta.status_code == 200
    assert resposta.json()["tem_acesso"] is False
