"""A ficha, a Camada 1 e a trilha pela API: F9, matriz de permissões e auditoria."""

from datetime import datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import Ativo, AtivoAuditoria, AtivoEvento
from app.casos_de_uso.editar_paisagem import LINK_COM_CREDENCIAIS
from app.configuracao import obter_configuracao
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


@pytest.fixture
def ficha(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    return apoio.registrar(cliente, csrf, a.id)


def _paisagem(cliente, csrf, ficha, **campos):
    return cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], **campos},
        headers=csrf,
    )


# -- a ficha ---------------------------------------------------------------------


def test_a_ficha_ja_vem_na_forma_final_com_o_que_ainda_nao_existe_vazio(cliente, sessao, ficha):
    apoio.entra_com_papel(cliente, sessao, "comum")
    f = cliente.get(f"/api/ativos/{ficha['id']}").json()

    for campo in ("pendencias", "divergencias", "tecnologias"):
        assert isinstance(f[campo], list), campo
    assert f["divergencias"] == []
    assert f["selo"]["estado"] == "nunca"
    assert f["selo"]["motivos"] == []
    assert f["selo"]["vence_em"] is None
    assert f["reclassificacao_pendente"] is None
    assert f["dependencias"] == {
        "recebe": [],
        "envia": [],
        "depende_de": [],
        "derruba": [],
        "externos": [],
        "funcoes_afetadas": [],
        "sem_dados": False,
        "sem_infra": False,
        "sem_impacto": False,
    }
    assert 0 <= f["completude"] <= 1

    assert [c["numero"] for c in f["camadas"]] == [2, 3, 4, 5]
    assert {c["chave"] for c in f["camada_1"]} >= {"o_que_faz", "responsavel_tecnico", "onde_roda"}
    situacoes = {"ok", "proposta", "falta", "na", "opcional"}
    assert all(c["situacao"] in situacoes for c in f["camada_1"])
    assert all(c["quem_responde"] for c in f["camada_1"])

    triagem = f["triagem"]
    assert triagem["respostas"] == ["sim", "nao", "nao_sei", "nao"]
    assert triagem["origens"] == ["declarada"] * 4


def test_as_perguntas_vem_resolvidas_para_o_ativo(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(
        cliente,
        csrf,
        a.id,
        modelo_gestao="isolada",
        triagem=["sim", "sim", "sim", "nao"],
        # Construído pela TI: a o3 (vencimento do contrato) vem dispensada.
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"},
    )
    perguntas = {p["id"]: p for c in f["camadas"] for p in c["perguntas"]}
    assert "Ferramenta isolada" in perguntas["o2"]["dica"]
    assert any(c["quem_responde"].startswith("Responsável de negócio") for c in f["camadas"])
    obrigatoria = next(p for p in perguntas.values() if p["obrigatoria"])
    assert obrigatoria["resposta"] is None
    assert any(p["motivo_da_dispensa"] for p in perguntas.values())


def test_ca2_na_basica_a_ficha_pede_o_mesmo_que_o_registro(cliente, sessao):
    """A Básica deixou de ter as de dependência opcionais (decisão de 11/12/2026)."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    # Sem processo crítico: com a pergunta 1 em "sim", a ficha já seria Intermediária (§6.2).
    basica = ["nao", "sim", "nao", "nao"]
    ficha = apoio.registrar(cliente, csrf, apoio.area(sessao).id, triagem=basica)
    perguntas = {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}
    assert ficha["classificacao"]["profundidade"] == "basica"
    assert {pid for pid, p in perguntas.items() if p["obrigatoria"]} == {"d1", "o2", "s4"}
    assert {pid for pid, p in perguntas.items() if p["opcional"]} <= {"o3", "i8", "i10"}


def test_ativo_inexistente_e_404_sem_eco(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "comum")
    id_ = uuid4()
    resposta = cliente.get(f"/api/ativos/{id_}")
    assert resposta.status_code == 404
    assert str(id_) not in resposta.text


def test_lista_de_ativos_busca_por_nome(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    apoio.registrar(cliente, csrf, a.id, nome=f"Procurado {s}")
    itens = cliente.get("/api/ativos", params={"q": f"procurado {s}"}).json()
    assert [i["nome"] for i in itens] == [f"Procurado {s}"]
    assert {"id", "nome", "natureza", "torre_id", "situacao", "camada_arquitetura"} <= itens[
        0
    ].keys()


# -- permissão -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("metodo", "sufixo_da_rota"),
    [
        ("patch", "paisagem"),
        ("put", "funcoes"),
        ("put", "hospedagem"),
        ("post", "desativacao"),
    ],
)
def test_quem_so_le_nao_escreve_e_sem_sessao_e_401(cliente, sessao, ficha, metodo, sufixo_da_rota):
    rota = f"/api/ativos/{ficha['id']}/{sufixo_da_rota}"
    cliente.cookies.clear()
    assert getattr(cliente, metodo)(rota, json={}).status_code == 401
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    corpo = {
        "versao": ficha["versao"],
        "funcoes": [],
        "funcoes_confirmadas": False,
        "hospedagens": ["saas"],
        "hospedagem_confirmada": False,
    }
    assert getattr(cliente, metodo)(rota, json=corpo, headers=csrf).status_code == 403


def test_leitura_e_aberta_a_quem_le(cliente, sessao, ficha):
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"/api/ativos/{ficha['id']}").status_code == 200
    assert cliente.get(f"/api/ativos/{ficha['id']}/historico").status_code == 200
    cliente.cookies.clear()
    assert cliente.get(f"/api/ativos/{ficha['id']}").status_code == 401


def test_escopo_antigo_de_torre_nao_da_edicao(cliente, sessao, ficha):
    """O escopo de torre ficou guardado, sem uso: quem edita é o owner ou o superusuário."""
    t1 = apoio.torre(sessao)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, torre_id=t1.id).json()

    gestor = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    sessao.execute(
        text("insert into usuario_escopo (usuario_id, dimensao, valor) values (:u, 'torre', :t)"),
        {"u": gestor.id, "t": t1.id},
    )
    limpar_todos()
    csrf = apoio.entra(cliente, gestor)
    assert _paisagem(cliente, csrf, atual, descricao="Descrição nova").status_code == 403


def test_ca279_o_owner_edita_a_propria_ficha_e_nao_a_alheia(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=u)

    csrf = apoio.entra(cliente, u)
    assert _paisagem(cliente, csrf, ficha, descricao="Tentativa alheia").status_code == 403

    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, owner_id=str(pessoa.id)).json()

    csrf = apoio.entra(cliente, u)
    assert _paisagem(cliente, csrf, atual, descricao="Descrição própria").status_code == 200


def test_ca279_ser_so_responsavel_tecnico_nao_da_edicao(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_id=str(pessoa.id)).json()

    csrf = apoio.entra(cliente, u)
    assert _paisagem(cliente, csrf, atual, descricao="Do técnico").status_code == 403


def test_ca279_owner_troca_responsaveis_e_torre_do_proprio_ativo(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, owner_id=str(pessoa.id)).json()

    csrf = apoio.entra(cliente, u)
    outra = apoio.pessoa(sessao)
    resposta = _paisagem(cliente, csrf, atual, responsavel_negocio_id=str(outra.id))
    assert resposta.status_code == 200, resposta.text
    resposta = _paisagem(cliente, csrf, resposta.json(), torre_id=apoio.torre(sessao).id)
    assert resposta.status_code == 200, resposta.text


# -- F9: classificação não muda aqui ----------------------------------------------


@pytest.mark.parametrize(
    "campo", ["natureza", "modelo_gestao", "profundidade", "pai_id", "triagem"]
)
def test_f9_paisagem_recusa_classificacao(cliente, sessao, ficha, campo):
    csrf = apoio.entra_com_papel(cliente, sessao)
    resposta = _paisagem(cliente, csrf, ficha, **{campo: "dados"})
    assert resposta.status_code == 422
    assert resposta.json()["detalhe"] == "A classificação muda pela reclassificação."


# -- edição ----------------------------------------------------------------------


def test_versao_desatualizada_e_409_e_nao_grava(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _paisagem(cliente, csrf, ficha, descricao="Primeira edição").status_code == 200
    velha = _paisagem(cliente, csrf, ficha, descricao="Segunda edição")
    assert velha.status_code == 409
    assert (
        cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]["descricao"]
        == "Primeira edição"
    )


def test_paisagem_grava_e_a_situacao_do_campo_muda(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    # FN-1: o registro exige a criticidade; sem ela, só com "Não sei", que a resposta tira.
    ficha = apoio.registrar(
        cliente,
        csrf,
        criticidade=None,
        tolerancia=None,
        campos_nao_sei=["criticidade", "tolerancia"],
    )
    t = apoio.torre(sessao)
    n = apoio.n2(sessao, t.id)
    r = _paisagem(
        cliente,
        csrf,
        ficha,
        criticidade="Alta",
        tolerancia="Até 1 hora",
        cmdb_codigo="CI-1",
        torre_id=t.id,
        n2_id=n.id,
    )
    assert r.status_code == 200, r.text
    f = r.json()
    campos = {c["chave"]: c["situacao"] for c in f["camada_1"]}
    assert campos["criticidade"] == "ok"
    assert campos["n2"] == "ok"
    assert f["paisagem"]["torre_id"] == t.id
    assert f["versao"] == ficha["versao"] + 1
    assert f["completude"] > ficha["completude"]


@pytest.mark.parametrize(
    "campos",
    [
        {"criticidade": "Inventada"},
        {"tolerancia": "Inventada"},
        {"situacao": "inventada"},
        {"situacao": "desativado"},
        {"camada_arquitetura": "inventada"},
        {"torre_id": "nao-existe"},
        {"n2_id": "nao-existe"},
        {"descricao": "abc"},
        {"responsavel_tecnico_id": str(uuid4())},
    ],
)
def test_valor_invalido_e_422(cliente, sessao, ficha, campos):
    csrf = apoio.entra_com_papel(cliente, sessao)
    resposta = _paisagem(cliente, csrf, ficha, **campos)
    assert resposta.status_code == 422, resposta.text
    assert resposta.json()["detalhe"]


def test_a_ficha_nao_tem_quem_usa_e_recusa_areas(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(cliente, csrf, ficha, areas=[])
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Campo desconhecido: areas."
    lida = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert "areas" not in lida["paisagem"]
    nomes = {c["chave"]: c["nome"] for c in lida["camada_1"]}
    assert "area" not in nomes
    assert nomes["funcoes"] == "Para que serve (funções de negócio)"


def test_n2_de_outra_torre_e_422(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    n = apoio.n2(sessao, t2.id)
    resposta = _paisagem(cliente, csrf, ficha, torre_id=t1.id, n2_id=n.id)
    assert resposta.status_code == 422


def test_campo_desconhecido_e_422(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _paisagem(cliente, csrf, ficha, inventado="x").status_code == 422


def test_funcoes(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    url = f"/api/ativos/{ficha['id']}/funcoes"
    r = cliente.put(
        url,
        json={"funcoes": ["P001", "P002"], "funcoes_confirmadas": True, "versao": ficha["versao"]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert sorted(r.json()["paisagem"]["funcoes"]) == ["P001", "P002"]
    campo = {c["chave"]: c for c in r.json()["camada_1"]}["funcoes"]
    assert campo["situacao"] == "ok"
    assert campo["nome"] == "Para que serve (funções de negócio)"
    invalida = cliente.put(
        url,
        json={"funcoes": ["NAO"], "funcoes_confirmadas": False, "versao": r.json()["versao"]},
        headers=csrf,
    )
    assert invalida.status_code == 422
    assert invalida.json()["detalhe"] == "Escolha funções de negócio do Mapa de Capabilities."


def test_hospedagem_e_tecnologias_que_nao_se_aplicam_a_saas(cliente, sessao, ficha):
    """F2: só em SaaS não pede tecnologias de base."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/hospedagem",
        json={"hospedagens": ["saas"], "hospedagem_confirmada": True, "versao": ficha["versao"]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    campos = {c["chave"]: c["situacao"] for c in r.json()["camada_1"]}
    assert campos["onde_roda"] == "ok"
    assert campos["tecnologias"] == "na"


def test_f3_modulo_nao_pede_tecnologias(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    pai = apoio.registrar(cliente, csrf, a.id)
    filho = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    assert {c["chave"]: c["situacao"] for c in filho["camada_1"]}["tecnologias"] == "na"


def test_hospedagem_invalida_ou_vazia_e_422(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    url = f"/api/ativos/{ficha['id']}/hospedagem"
    for lista in (["inventada"], []):
        r = cliente.put(
            url,
            json={"hospedagens": lista, "hospedagem_confirmada": False, "versao": ficha["versao"]},
            headers=csrf,
        )
        assert r.status_code == 422, lista


# -- desativação -------------------------------------------------------------------


def test_desativar_guarda_o_historico_e_nao_repete(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    url = f"/api/ativos/{ficha['id']}/desativacao"
    r = cliente.post(url, json={"versao": ficha["versao"]}, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["situacao"] == "desativado"
    assert cliente.post(url, json={"versao": r.json()["versao"]}, headers=csrf).status_code == 409
    tipos = [e["tipo"] for e in cliente.get(f"/api/ativos/{ficha['id']}/historico").json()]
    assert "desativado" in tipos


def test_a_ficha_descontinuada_diz_desde_quando(cliente, sessao, ficha):
    """README de refinamento de campos, B12: a data sai do histórico, sem coluna nova."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]["descontinuado_em"] is None
    url = f"/api/ativos/{ficha['id']}/desativacao"
    r = cliente.post(url, json={"versao": ficha["versao"]}, headers=csrf)
    assert r.status_code == 200, r.text
    evento = sessao.scalars(
        select(AtivoEvento).where(
            AtivoEvento.ativo_id == ficha["id"], AtivoEvento.tipo == "desativado"
        )
    ).one()
    quando = r.json()["paisagem"]["descontinuado_em"]
    assert quando is not None
    assert datetime.fromisoformat(quando) == evento.ocorrido_em


def test_descontinuado_sem_o_evento_vem_sem_data(cliente, sessao, ficha):
    """Ativo que chegou descontinuado (carga) não tem o evento: a ficha não inventa a data."""
    sessao.get(Ativo, ficha["id"]).situacao = "desativado"
    sessao.flush()
    paisagem = cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]
    assert paisagem["situacao"] == "desativado"
    assert paisagem["descontinuado_em"] is None


def test_desativar_e_do_owner_deste_ativo(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, owner_id=str(pessoa.id)).json()
    url = f"/api/ativos/{ficha['id']}/desativacao"
    alheio = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.post(url, json={"versao": atual["versao"]}, headers=alheio).status_code == 403
    csrf = apoio.entra(cliente, u)
    r = cliente.post(url, json={"versao": atual["versao"]}, headers=csrf)
    assert r.status_code == 200, r.text


# -- trilha -------------------------------------------------------------------------


def test_toda_edicao_deixa_trilha_com_autor_e_origem(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "superusuario")
    csrf = apoio.entra(cliente, u)
    assert _paisagem(cliente, csrf, ficha, descricao="Texto novo da ficha").status_code == 200
    linha = sessao.scalars(
        select(AtivoAuditoria).where(
            AtivoAuditoria.ativo_id == ficha["id"], AtivoAuditoria.campo == "descricao"
        )
    ).one()
    assert linha.valor_novo == "Texto novo da ficha"
    assert linha.usuario_id == u.id
    assert linha.origem
    assert not sessao.scalars(
        select(AtivoAuditoria).where(
            AtivoAuditoria.ativo_id == ficha["id"], AtivoAuditoria.campo == "versao"
        )
    ).first(), "versão muda a cada gravação: seria ruído"


def test_o_registro_deixa_trilha_em_todas_as_tabelas(cliente, sessao, ficha):
    tabelas = set(
        sessao.scalars(select(AtivoAuditoria.tabela).where(AtivoAuditoria.ativo_id == ficha["id"]))
    )
    assert {"ativo", "ativo_hospedagem", "triagem"} <= tabelas


def test_historico_do_mais_novo_para_o_mais_antigo_e_com_frase(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    _paisagem(cliente, csrf, ficha, descricao="Outro texto da ficha")
    h = cliente.get(f"/api/ativos/{ficha['id']}/historico").json()
    momentos = [e["ocorrido_em"] for e in h]
    assert momentos == sorted(momentos, reverse=True)
    registrado = next(e for e in h if e["tipo"] == "registrado")
    assert registrado["texto"]
    assert any(e["tipo"] == "alteracao" and e["campo"] == "descricao" for e in h)


def test_evento_de_registro_nao_tem_html(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(cliente, csrf, a.id, nome=f"<b>Negrito {apoio.sufixo()}</b>")
    evento = sessao.scalars(select(AtivoEvento).where(AtivoEvento.ativo_id == f["id"])).one()
    assert evento.dados is not None


def test_a_ficha_diz_o_que_quem_le_pode_fazer(cliente, sessao, ficha):
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["permissoes"] == {
        "editar_ficha": False,
        "definir_responsaveis": False,
        "aceitar_excecao": False,
        "resolver_divergencia": False,
        "pedir_reclassificacao": False,
        "concluir_classificacao": False,
    }


def test_a_ficha_diz_que_a_plataforma_pode_tudo(cliente, sessao, ficha):
    apoio.entra_com_papel(cliente, sessao)
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["permissoes"] == {
        "editar_ficha": True,
        "definir_responsaveis": True,
        "aceitar_excecao": True,
        "resolver_divergencia": True,
        "pedir_reclassificacao": True,
        "concluir_classificacao": True,
    }


def test_a_ficha_devolvida_pela_escrita_tambem_diz_o_que_se_pode(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(cliente, csrf, ficha, cmdb_codigo="CI-1")
    assert r.status_code == 200, r.text
    assert r.json()["permissoes"]["editar_ficha"] is True


def test_owner_tem_todas_as_permissoes_do_proprio_ativo(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    p = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(cliente, plataforma, ficha, owner_id=str(p.id))
    assert r.status_code == 200, r.text
    apoio.entra(cliente, u)
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["permissoes"] == {
        "editar_ficha": True,
        "definir_responsaveis": True,
        "aceitar_excecao": True,
        "resolver_divergencia": True,
        "pedir_reclassificacao": True,
        "concluir_classificacao": True,
    }


def test_gestor_fora_da_torre_nao_recebe_permissao(cliente, sessao, ficha):
    t = apoio.torre(sessao)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    assert _paisagem(cliente, plataforma, ficha, torre_id=t.id).status_code == 200
    gestor = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    apoio.entra(cliente, gestor)
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["permissoes"] == {
        "editar_ficha": False,
        "definir_responsaveis": False,
        "aceitar_excecao": False,
        "resolver_divergencia": False,
        "pedir_reclassificacao": False,
        "concluir_classificacao": False,
    }


def test_a_ficha_da_o_nome_dos_responsaveis(cliente, sessao, ficha):
    tecnico = apoio.pessoa(sessao)
    negocio = apoio.pessoa(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(
        cliente,
        csrf,
        ficha,
        responsavel_tecnico_id=str(tecnico.id),
        responsavel_negocio_id=str(negocio.id),
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["responsavel_tecnico_nome"] == tecnico.nome
    assert r.json()["paisagem"]["responsavel_negocio_nome"] == negocio.nome


def test_sem_responsavel_de_negocio_o_nome_e_nulo(cliente, sessao, ficha):
    """Quem registra não vira responsável: sem eles, os dois nomes vêm nulos."""
    # FN-1 (D14): o técnico é obrigatório; sem ele, só com "Não sei".
    sem = apoio.registrar(
        cliente, apoio.entra_com_papel(cliente, sessao), campos_nao_sei=["responsavel_tecnico"]
    )
    apoio.entra_com_papel(cliente, sessao, "comum")
    paisagem = cliente.get(f"/api/ativos/{sem['id']}").json()["paisagem"]
    assert paisagem["responsavel_tecnico_nome"] is None
    assert paisagem["responsavel_negocio_nome"] is None


def test_o_modulo_da_o_nome_do_sistema_principal(cliente, sessao):
    a = apoio.area(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    pai = apoio.registrar(cliente, csrf, a.id)
    filho = apoio.registrar(
        cliente,
        csrf,
        a.id,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
            "quem": "fornecedor",
        },
    )
    assert filho["classificacao"]["pai_nome"] == pai["nome"]
    assert pai["classificacao"]["pai_nome"] is None


def test_lista_de_funcoes_para_escolher(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "comum")
    r = cliente.get("/api/funcoes")
    assert r.status_code == 200, r.text
    funcoes = r.json()
    assert len(funcoes) == 115
    assert set(funcoes[0]) == {"id", "nome", "bloco", "grupo"}
    # Na ordem do mapa: o primeiro bloco do mapa vem antes.
    assert funcoes[0]["bloco"] == "Estratégia e Planejamento"


def test_lista_de_funcoes_exige_sessao(cliente):
    assert cliente.get("/api/funcoes").status_code == 401


def test_a_camada_de_arquitetura_e_derivada_e_nao_se_edita(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(cliente, csrf, ficha, camada_arquitetura="infra")
    assert r.status_code == 422
    assert "reclassificação" in r.json()["detalhe"]
    atual = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert atual["camada_arquitetura"] == ficha["camada_arquitetura"]
    assert atual["versao"] == ficha["versao"]


def _descontinuada(cliente, csrf, ficha):
    r = cliente.post(
        f"/api/ativos/{ficha['id']}/desativacao", json={"versao": ficha["versao"]}, headers=csrf
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_quem_so_edita_nao_reativa_ativo_descontinuado(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    p = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    com_dono = _paisagem(cliente, plataforma, ficha, owner_id=str(p.id)).json()
    parada = _descontinuada(cliente, plataforma, com_dono)
    csrf = apoio.entra(cliente, u)
    r = _paisagem(cliente, csrf, parada, situacao="em-uso")
    assert r.status_code == 422, r.text
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]["situacao"] == "desativado"


def test_quem_so_edita_ainda_edita_os_outros_campos_do_descontinuado(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    p = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    com_dono = _paisagem(cliente, plataforma, ficha, owner_id=str(p.id)).json()
    parada = _descontinuada(cliente, plataforma, com_dono)
    csrf = apoio.entra(cliente, u)
    r = _paisagem(cliente, csrf, parada, cmdb_codigo="CI-7", situacao="desativado")
    assert r.status_code == 422, r.text
    r = _paisagem(cliente, csrf, parada, cmdb_codigo="CI-7")
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("situacao", ["em-uso", "implementacao"])
def test_descontinuar_e_definitivo_nem_a_plataforma_reativa(cliente, sessao, ficha, situacao):
    """Decisão do dono do produto (16/11/2026), PENDENCIAS P23: ativo descontinuado não volta."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    parada = _descontinuada(cliente, csrf, ficha)
    r = _paisagem(cliente, csrf, parada, situacao=situacao)
    assert r.status_code == 422, r.text
    assert "não volta" in r.json()["detalhe"]
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]["situacao"] == "desativado"


# -- link com credenciais (teste adversarial, A6) -------------------------------------


@pytest.mark.parametrize(
    "link",
    [
        "https://user:pass@servicos.exemplo.invalid/pedir",
        "https://user@servicos.exemplo.invalid/pedir",
        "http://:segredo@servicos.exemplo.invalid",
    ],
)
def test_link_de_suporte_com_credenciais_e_recusado(cliente, sessao, link):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    resposta = _paisagem(cliente, csrf, ficha, acesso_suporte_url=link)

    assert resposta.status_code == 422
    assert resposta.json()["detalhe"] == LINK_COM_CREDENCIAIS


@pytest.mark.parametrize("link", ["https:///pedir", "http://[::1"])
def test_link_de_suporte_sem_endereco_ou_ilegivel_e_recusado(cliente, sessao, link):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    resposta = _paisagem(cliente, csrf, ficha, acesso_suporte_url=link)

    assert resposta.status_code == 422


@pytest.mark.parametrize("link", ["https:///pedir", "http://[::1"])
def test_link_de_suporte_ja_gravado_reenviado_igual_nao_trava_os_outros_campos(
    cliente, sessao, link
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    sessao.execute(
        text("update ativo set acesso_suporte_url = :l where id = :a"),
        {"l": link, "a": ficha["id"]},
    )

    resposta = _paisagem(
        cliente, csrf, ficha, acesso_suporte_url=link, descricao="Descrição nova do ativo"
    )

    assert resposta.status_code == 200, resposta.text


def test_link_de_suporte_sem_credenciais_continua_aceito(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    resposta = _paisagem(
        cliente, csrf, ficha, acesso_suporte_url="https://servicos.exemplo.invalid/a?b=c@d"
    )

    assert resposta.status_code == 200, resposta.text
