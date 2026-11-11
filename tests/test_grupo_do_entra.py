"""O grupo do Entra ID no portal: escolher responsáveis e conceder acesso antes do login."""

# ruff: noqa: F401, F811

import pytest
from sqlalchemy import select

from app.api.diretorio import obter_diretorio
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.provisionar_usuario import provisionar
from app.configuracao import Configuracao
from app.seguranca.cache_de_autorizacao import limpar_todos
from app.seguranca.diretorio_entra import DiretorioFicticio, DiretorioIndisponivel, Membro
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao


class _Grupo:
    def __init__(self, membros):
        self.lista = list(membros)

    def membros(self):
        return self.lista


@pytest.fixture
def grupo():
    s = apoio.sufixo()
    g = _Grupo(
        Membro(oid=f"oid-{s}-{i}", nome=f"Membro {s} {i}", email=f"m{i}.{s}@exemplo.invalid")
        for i in range(1, 4)
    )
    app.dependency_overrides[obter_diretorio] = lambda: g
    return g


@pytest.fixture
def adm(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


# -- lista ---------------------------------------------------------------------------


def test_lista_diz_o_que_cada_membro_ja_e_no_portal(cliente, sessao, grupo, adm):
    m1, m2, m3 = grupo.lista
    sessao.add(Pessoa(nome="Já cadastrada", email=m1.email.upper(), versao=1))
    u = apoio.usuario_com_papel(sessao, "leitura")
    u.entra_object_id, u.email = m2.oid, m2.email
    sessao.flush()

    r = cliente.get("/api/diretorio/membros")
    assert r.status_code == 200, r.text
    por_oid = {x["oid"]: x for x in r.json()}
    assert por_oid[m1.oid]["pessoa_id"] is not None
    assert (por_oid[m2.oid]["usuario_id"], por_oid[m2.oid]["tem_acesso"]) == (str(u.id), True)
    assert (por_oid[m3.oid]["pessoa_id"], por_oid[m3.oid]["usuario_id"]) == (None, None)

    filtrada = cliente.get("/api/diretorio/membros", params={"q": m3.email[:6].upper()}).json()
    assert [x["oid"] for x in filtrada] == [m3.oid]


def test_quem_trocou_de_email_no_entra_continua_cadastrado(cliente, sessao, grupo, adm):
    """A pessoa está ligada ao usuário do mesmo `oid`, com o e-mail antigo."""
    m2 = grupo.lista[1]
    u = apoio.usuario_com_papel(sessao, "leitura")
    u.entra_object_id = m2.oid
    sessao.flush()
    p = Pessoa(nome="Nome antigo", email=f"antigo.{u.email}", usuario_id=u.id, versao=1)
    sessao.add(p)
    sessao.flush()

    [x] = [x for x in cliente.get("/api/diretorio/membros").json() if x["oid"] == m2.oid]
    assert x["pessoa_id"] == str(p.id)
    r = cliente.post("/api/organizacao/pessoas/do-diretorio", json={"oids": [m2.oid]}, headers=adm)
    assert r.status_code == 201, r.text
    assert r.json() == {"novas": 0, "ja_havia": 1}


def test_conta_de_mesmo_email_e_outro_oid_nao_e_o_membro(cliente, sessao, grupo, adm):
    m1 = grupo.lista[0]
    outra = apoio.usuario_com_papel(sessao, "leitura")
    outra.email = m1.email
    sessao.flush()
    [x] = [x for x in cliente.get("/api/diretorio/membros").json() if x["oid"] == m1.oid]
    assert (x["usuario_id"], x["tem_acesso"]) == (None, False)


def test_sem_grupo_configurado_diz_o_que_falta(cliente, adm):
    app.dependency_overrides[obter_diretorio] = lambda: None
    r = cliente.get("/api/diretorio/membros")
    assert r.status_code == 503
    assert "ENTRA_GRUPO_ID" in r.json()["detalhe"]


def test_graph_fora_do_ar_vira_503_com_frase_para_gente(cliente, adm):
    class Fora:
        def membros(self):
            raise DiretorioIndisponivel("Graph recusou: 403")

    app.dependency_overrides[obter_diretorio] = lambda: Fora()
    r = cliente.get("/api/diretorio/membros")
    assert r.status_code == 503
    assert "403" not in r.json()["detalhe"]
    assert "Tente novamente" in r.json()["detalhe"]


# -- pessoas -------------------------------------------------------------------------


def test_cadastrar_todos_nao_duplica_e_liga_quem_ja_entrou(cliente, sessao, grupo, adm):
    m1, m2, m3 = grupo.lista
    sessao.add(Pessoa(nome="Já cadastrada", email=m1.email, versao=1))
    u = apoio.usuario_com_papel(sessao, "leitura")
    u.entra_object_id, u.email = m2.oid, m2.email
    # Mesmo e-mail, outro `oid`: outra conta. Ligar por e-mail daria a pessoa a ela.
    outra = apoio.usuario_com_papel(sessao, "leitura")
    outra.email = m3.email
    sessao.flush()

    r = cliente.post("/api/organizacao/pessoas/do-diretorio", json={"oids": None}, headers=adm)
    assert r.status_code == 201, r.text
    assert r.json() == {"novas": 2, "ja_havia": 1}
    p2 = sessao.scalar(select(Pessoa).where(Pessoa.email == m2.email))
    assert (p2.nome, p2.usuario_id) == (m2.nome, u.id)
    p3 = sessao.scalar(select(Pessoa).where(Pessoa.email == m3.email))
    assert p3.usuario_id is None

    de_novo = cliente.post("/api/organizacao/pessoas/do-diretorio", json={}, headers=adm)
    assert de_novo.json() == {"novas": 0, "ja_havia": 3}


def test_cadastrar_so_os_escolhidos_e_recusar_quem_nao_e_do_grupo(cliente, sessao, grupo, adm):
    m1, _, m3 = grupo.lista
    r = cliente.post("/api/organizacao/pessoas/do-diretorio", json={"oids": [m3.oid]}, headers=adm)
    assert r.json() == {"novas": 1, "ja_havia": 0}
    assert sessao.scalar(select(Pessoa.id).where(Pessoa.email == m1.email)) is None
    fora = cliente.post(
        "/api/organizacao/pessoas/do-diretorio", json={"oids": ["oid-inventado"]}, headers=adm
    )
    assert fora.status_code == 404


# -- acesso antes do primeiro login ------------------------------------------------


def test_conceder_antes_do_login_e_o_login_chega_com_o_papel(cliente, sessao, grupo, adm):
    m1 = grupo.lista[0]
    sem_acesso = cliente.get("/api/acessos/diretorio").json()
    assert m1.oid in {x["oid"] for x in sem_acesso}

    r = cliente.post("/api/acessos/do-diretorio", json={"oid": m1.oid}, headers=adm)
    assert r.status_code == 201, r.text
    usuario_id = r.json()["usuario_id"]
    preparado = sessao.get(Usuario, usuario_id)
    assert (preparado.email, preparado.papel_id, preparado.ultimo_acesso_em) == (
        m1.email,
        None,
        None,
    )

    concedido = cliente.put(
        f"/api/acessos/{usuario_id}", json={"papel": "leitura", "versao_vista": None}, headers=adm
    )
    assert concedido.status_code == 204, concedido.text
    assert m1.oid not in {x["oid"] for x in cliente.get("/api/acessos/diretorio").json()}

    # O primeiro login acha a linha pelo `oid`, e não cria outra.
    limpar_todos()
    entrou = provisionar(sessao, entra_object_id=m1.oid, email=m1.email, nome=m1.nome)
    assert str(entrou.id) == usuario_id
    assert entrou.papel is not None and entrou.papel.codigo == "leitura"


def test_preparar_de_novo_devolve_o_mesmo_usuario(cliente, grupo, adm):
    oid = grupo.lista[1].oid
    a = cliente.post("/api/acessos/do-diretorio", json={"oid": oid}, headers=adm).json()
    b = cliente.post("/api/acessos/do-diretorio", json={"oid": oid}, headers=adm).json()
    assert a == b


def test_preparar_quem_nao_e_do_grupo_ou_tem_email_de_outra_conta(cliente, sessao, grupo, adm):
    fora = cliente.post("/api/acessos/do-diretorio", json={"oid": "oid-inventado"}, headers=adm)
    assert fora.status_code == 404
    m3 = grupo.lista[2]
    outro = apoio.usuario_com_papel(sessao, None)
    outro.email = m3.email
    sessao.flush()
    r = cliente.post("/api/acessos/do-diretorio", json={"oid": m3.oid}, headers=adm)
    assert r.status_code == 409


# -- permissão -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("metodo", "rota", "corpo", "papel_sem", "papel_com"),
    [
        ("GET", "/api/diretorio/membros", None, "gestor_torre", "plataforma"),
        ("POST", "/api/organizacao/pessoas/do-diretorio", {}, "gestor_torre", "plataforma"),
        ("GET", "/api/acessos/diretorio", None, "arquitetura", "plataforma"),
        ("POST", "/api/acessos/do-diretorio", {"oid": "x"}, "arquitetura", "plataforma"),
    ],
)
def test_so_quem_administra_ve_e_mexe_no_grupo(
    cliente, sessao, grupo, metodo, rota, corpo, papel_sem, papel_com
):
    csrf = apoio.entra_com_papel(cliente, sessao, papel_sem)
    assert cliente.request(metodo, rota, json=corpo, headers=csrf).status_code == 403
    csrf = apoio.entra_com_papel(cliente, sessao, papel_com)
    assert cliente.request(metodo, rota, json=corpo, headers=csrf).status_code != 403
    cliente.cookies.clear()
    assert cliente.request(metodo, rota, json=corpo).status_code == 401


def test_o_diretorio_inventado_so_com_a_chave_ligada():
    assert isinstance(obter_diretorio(Configuracao(diretorio_mock=True)), DiretorioFicticio)
    assert obter_diretorio(Configuracao(diretorio_mock=False, entra_grupo_id=None)) is None
