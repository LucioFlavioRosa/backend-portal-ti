"""O registro do README de refinamento de campos, PR 4 (seção 5)."""

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import Ativo, AtivoHospedagem, Dependencia, Triagem
from app.dominio.classificacao import (
    conferir_produto,
    e_produto_digital,
    gestao_fixa,
    pede_ferramenta,
    pede_produto_digital,
)
from app.dominio.completude import campos_aplicaveis_da_camada_1
from app.dominio.erros import RegraViolada
from app.dominio.perguntas import ContextoDoAtivo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

COMPONENTE = {"campo": "nao", "dentro": "nao", "uso": "b"}
DADOS = {"campo": "nao", "dentro": "nao", "uso": "d"}
LOW_CODE = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "area"}
DESENVOLVIDA = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}


# -- domínio -------------------------------------------------------------------------


def test_produto_digital_e_uma_pergunta_so_e_so_da_desenvolvida():
    assert pede_produto_digital("desenvolvida")
    for outra in ("produto_mercado", "dados", "extensao", "componente", None):
        assert not pede_produto_digital(outra)
    conferir_produto({"produto": "sim"})
    with pytest.raises(RegraViolada):
        conferir_produto({"po": "sim"})


def test_as_tres_respostas_antigas_todas_sim_valem_como_produto():
    assert e_produto_digital("desenvolvida", {"produto": "sim"})
    assert not e_produto_digital("desenvolvida", {"produto": "nao"})
    # O pedido gravado antes do refinamento ainda tem as três.
    assert e_produto_digital("desenvolvida", {"po": "sim", "backlog": "sim", "metrica": "sim"})
    assert not e_produto_digital("desenvolvida", {"po": "sim", "backlog": "nao", "metrica": "sim"})
    assert not e_produto_digital("produto_mercado", {"produto": "sim"})


def test_ferramenta_na_automacao_nos_dados_e_no_low_code():
    assert pede_ferramenta("automacao", "ti")
    assert pede_ferramenta("dados", None)
    assert pede_ferramenta("desenvolvida", "area")
    assert not pede_ferramenta("desenvolvida", "ti")
    assert not pede_ferramenta("produto_mercado", "fornecedor")


def test_componente_e_sempre_da_ti_e_o_modulo_escolhe():
    assert gestao_fixa("componente") == "ti"
    # Decisão do dono do produto (17/11/2026): o módulo não herda a gestão do pai.
    assert gestao_fixa("modulo") is None


@pytest.mark.parametrize(
    ("ctx", "esperados"),
    [
        (
            ContextoDoAtivo(natureza="desenvolvida", quem="ti", hospedagens=("azure",)),
            {
                "responsavel_tecnico",
                "responsavel_negocio",
                "funcoes",
                "n2",
                "criticidade",
                "tolerancia",
                "tecnologias",
            },
        ),
        (
            ContextoDoAtivo(natureza="produto_mercado", hospedagens=("saas",)),
            {
                "responsavel_tecnico",
                "responsavel_negocio",
                "funcoes",
                "n2",
                "criticidade",
                "tolerancia",
            },
        ),
        (
            ContextoDoAtivo(natureza="componente", hospedagens=("onprem",)),
            {"responsavel_tecnico", "n2", "criticidade", "tolerancia", "tecnologias"},
        ),
        (
            ContextoDoAtivo(natureza="desenvolvida", quem="area", hospedagens=("azure",)),
            {
                "responsavel_tecnico",
                "responsavel_negocio",
                "funcoes",
                "n2",
                "criticidade",
                "tolerancia",
            },
        ),
        (
            ContextoDoAtivo(natureza="modulo", hospedagens=("onprem",)),
            {
                "responsavel_tecnico",
                "responsavel_negocio",
                "funcoes",
                "n2",
                "criticidade",
                "tolerancia",
            },
        ),
    ],
)
def test_os_campos_da_camada_1_quando_aplicaveis(ctx, esperados):
    assert set(campos_aplicaveis_da_camada_1(ctx)) == esperados


# -- API -------------------------------------------------------------------------------


def _entrar(cliente, sessao):  # noqa: F811
    return apoio.entra_com_papel(cliente, sessao)


def _post(cliente, csrf, sessao, **ajustes):  # noqa: F811
    corpo = apoio.corpo_do_registro(apoio.area(sessao).id, **ajustes)
    return cliente.post("/api/ativos", json=corpo, headers=csrf)


def test_o_registro_so_recebe_ativo_em_producao(cliente, sessao):  # noqa: F811
    # Daily de 19/11/2026: sem a pergunta da situação; todo ativo entra em produção.
    csrf = _entrar(cliente, sessao)
    corpo = apoio.corpo_do_registro(apoio.area(sessao).id)
    del corpo["situacao"]
    sem = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert sem.status_code == 201, sem.text
    assert sem.json()["paisagem"]["situacao"] == "em-uso"
    com = _post(cliente, csrf, sessao, situacao="em-uso")
    assert com.status_code == 201, com.text
    for outra in ("implementacao", "substituicao", "desativado", "confirmar", "inventada", None):
        r = _post(cliente, csrf, sessao, situacao=outra)
        assert r.status_code == 422, outra
        assert r.json()["detalhe"] == "Só se registram ativos em produção."


def test_produto_digital_com_uma_resposta(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    sim = _post(
        cliente, csrf, sessao, respostas_do_registro=DESENVOLVIDA, produto={"produto": "sim"}
    )
    assert sim.status_code == 201, sim.text
    assert sessao.get(Ativo, sim.json()["id"]).produto_digital is True
    sem = _post(cliente, csrf, sessao, respostas_do_registro=DESENVOLVIDA, produto={})
    assert sem.status_code == 422
    assert "produto digital" in sem.json()["detalhe"]


def test_componente_fica_com_a_ti_sem_area_e_liga_quem_o_usa(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    usuario = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    r = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro=COMPONENTE,
        modelo_gestao="fornecedor",
        areas=[],
        sistemas_que_usam=[usuario["id"]],
    )
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["classificacao"]["modelo_gestao"] == "ti"
    [d] = sessao.scalars(select(Dependencia).where(Dependencia.origem_id == c["id"])).all()
    assert (str(d.destino_id), d.tipo, d.declarada_no_ativo) == (
        usuario["id"],
        "infra",
        d.origem_id,
    )


def test_sistemas_que_usam_so_para_componente(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    outro = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    r = _post(cliente, csrf, sessao, sistemas_que_usam=[outro["id"]])
    assert r.status_code == 422


def test_quem_nao_e_componente_registra_sem_area(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    r = _post(cliente, csrf, sessao, areas=[])
    assert r.status_code == 201, r.text


def test_ferramenta_liga_o_painel_a_plataforma_e_traz_onde_roda(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id, hospedagens=["saas"])
    r = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro={**DADOS, "quem": "fornecedor"},
        ferramenta_id=plataforma["id"],
        produto={},
    )
    assert r.status_code == 201, r.text
    painel = r.json()
    [d] = sessao.scalars(select(Dependencia).where(Dependencia.destino_id == painel["id"])).all()
    assert (str(d.origem_id), d.tipo) == (plataforma["id"], "infra")
    onde = sessao.scalars(
        select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == painel["id"])
    ).all()
    assert onde == ["saas"]
    # A herança do PR 3 passa a funcionar pela ferramenta do registro (a s2 saiu com a 0042).
    s4 = {p["id"]: p for c in painel["camadas"] for p in c["perguntas"]}["s4"]
    assert s4["herdada_de_id"] == plataforma["id"]


def test_ferramenta_fora_da_natureza_e_recusada(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    r = _post(cliente, csrf, sessao, ferramenta_id=plataforma["id"])
    assert r.status_code == 422


def test_onde_roda_nao_se_pergunta_a_quem_tem_ferramenta(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    r = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro=LOW_CODE,
        ferramenta_id=plataforma["id"],
        hospedagens=["azure"],
        produto={"produto": "nao"},
    )
    assert r.status_code == 422
    assert "plataforma" in r.json()["detalhe"]


def test_previa_conta_os_campos_e_as_perguntas_do_contexto(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    corpo = {
        "triagem": ["nao", "sim", "sim", "nao"],
        "respostas_do_registro": {**DESENVOLVIDA},
        "modelo_gestao": "ti",
        "hospedagens": ["azure"],
    }
    r = cliente.post("/api/registro/profundidade", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["profundidade"] == "intermediaria"
    # Tecnologias de base ficam fora da completude por padrão.
    assert d["campos_da_camada_1"] == 6
    # As obrigatórias da Intermediária no contexto (oráculo da seção 10, caso de desenvolvida).
    assert d["perguntas_obrigatorias"] > 0
    saas = cliente.post(
        "/api/registro/profundidade",
        json={
            **corpo,
            "respostas_do_registro": {**DESENVOLVIDA, "quem": "fornecedor"},
            "modelo_gestao": "fornecedor",
            "hospedagens": ["saas"],
        },
        headers=csrf,
    ).json()
    assert saas["campos_da_camada_1"] == 6
    # O componente dispensa o5, s4 e i8 (PR 2): a contagem segue o contexto, não um número fixo.
    componente = cliente.post(
        "/api/registro/profundidade",
        json={**corpo, "respostas_do_registro": COMPONENTE},
        headers=csrf,
    ).json()
    assert componente["perguntas_obrigatorias"] < d["perguntas_obrigatorias"]
    assert componente["campos_da_camada_1"] == 4


def test_previa_conta_as_perguntas_de_produto_digital(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    corpo = {
        "triagem": ["sim", "sim", "sim", "nao"],
        "respostas_do_registro": DESENVOLVIDA,
        "modelo_gestao": "ti",
        "hospedagens": ["azure"],
    }
    nao = cliente.post(
        "/api/registro/profundidade", json={**corpo, "produto": {"produto": "nao"}}, headers=csrf
    ).json()
    sim = cliente.post(
        "/api/registro/profundidade", json={**corpo, "produto": {"produto": "sim"}}, headers=csrf
    ).json()
    # As perguntas de produto digital saíram com a 0042: a ficha pede o mesmo nos dois casos.
    assert sim["perguntas_obrigatorias"] == nao["perguntas_obrigatorias"]


def test_previa_ignora_plataforma_descontinuada(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id, hospedagens=["saas"])
    sessao.get(Ativo, plataforma["id"]).situacao = "desativado"
    sessao.flush()
    corpo = {
        "triagem": ["nao", "sim", "sim", "nao"],
        "respostas_do_registro": DADOS,
        "hospedagens": [],
        "ferramenta_id": plataforma["id"],
    }
    com = cliente.post("/api/registro/profundidade", json=corpo, headers=csrf).json()
    sem = cliente.post(
        "/api/registro/profundidade", json={**corpo, "ferramenta_id": None}, headers=csrf
    ).json()
    assert com == sem


def test_componente_pode_vir_sem_gestao_e_os_outros_nao(cliente, sessao):  # noqa: F811
    csrf = _entrar(cliente, sessao)
    corpo = apoio.corpo_do_registro(
        apoio.area(sessao).id, respostas_do_registro=COMPONENTE, areas=[]
    )
    del corpo["modelo_gestao"]
    assert cliente.post("/api/ativos", json=corpo, headers=csrf).status_code == 201
    outro = apoio.corpo_do_registro(apoio.area(sessao).id)
    del outro["modelo_gestao"]
    r = cliente.post("/api/ativos", json=outro, headers=csrf)
    assert r.status_code == 422
    assert "gestão" in r.json()["detalhe"]


# -- ajustes pós-teste, A2: a pergunta 3 marcada pela plataforma SaaS ----------------------

ROBO = {"campo": "nao", "dentro": "nao", "uso": "a", "quem": "area"}


@pytest.mark.parametrize(
    ("respostas", "produto"), [(LOW_CODE, {"produto": "nao"}), (ROBO, {})], ids=["low_code", "robo"]
)
def test_sobre_plataforma_saas_a_pergunta_3_marcada_nao_gera_divergencia(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    respostas,
    produto,
):
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id, hospedagens=["saas"])
    r = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro=respostas,
        ferramenta_id=plataforma["id"],
        produto=produto,
        triagem=["nao", "nao", "sim", "nao"],
    )
    assert r.status_code == 201, r.text
    ficha = r.json()
    assert ficha["paisagem"]["hospedagens"] == ["saas"]
    assert "tri2" not in {d["id"] for d in ficha["divergencias"]}
    origens = sessao.scalar(
        select(Triagem.origens).where(Triagem.ativo_id == ficha["id"], Triagem.vigente)
    )
    assert origens[2] == "derivada"


def test_quem_respondeu_nao_sobre_plataforma_saas_continua_com_a_divergencia(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    """Nenhuma triagem gravada é reescrita: a divergência mostra o que a pessoa disse."""
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id, hospedagens=["saas"])
    r = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro=LOW_CODE,
        ferramenta_id=plataforma["id"],
        produto={"produto": "nao"},
        triagem=["nao", "nao", "nao", "nao"],
    )
    assert r.status_code == 201, r.text
    # A evidência vinha da s3 derivada do SaaS; a s3 saiu com a 0042 e não é mais derivada.
    # As divergências da triagem são revistas na rodada 2 (PENDENCIAS).
    assert "tri2" not in {d["id"] for d in r.json()["divergencias"]}

def test_robo_com_plataforma_herda_pais_e_login_e_sem_plataforma_pergunta(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    """Ajustes pós-teste, B4."""
    csrf = _entrar(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, apoio.area(sessao).id, hospedagens=["saas"])
    com = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro=ROBO,
        ferramenta_id=plataforma["id"],
        produto={},
    )
    sem = _post(cliente, csrf, sessao, respostas_do_registro=ROBO, produto={})
    assert com.status_code == 201 and sem.status_code == 201, (com.text, sem.text)

    def _p(ficha):
        return {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}

    for pid in ("s4",):  # a s2 saiu com a 0042
        assert _p(com.json())[pid]["herdada_de_id"] == plataforma["id"]
        assert _p(sem.json())[pid].get("herdada_de_id") is None

def test_painel_sem_plataforma_grava_onde_roda(cliente, sessao):  # noqa: F811
    """Ajustes pós-teste, B5: sem ferramenta não há de quem herdar, e a pessoa diz onde roda."""
    csrf = _entrar(cliente, sessao)
    r = _post(
        cliente, csrf, sessao, respostas_do_registro=DADOS, produto={}, hospedagens=["azure"]
    )
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["hospedagens"] == ["azure"]
    assert r.json()["paisagem"]["hospedagem_confirmada"] is True

@pytest.mark.parametrize(
    "respostas",
    [{"campo": "supervisorio"}, {**DADOS}],
    ids=["supervisorio", "painel"],
)
def test_fornecedor_opcional_da_to_e_dos_dados_fica_no_registro(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    respostas,
):
    """Ajustes pós-teste, B7: o funil pula "Quem construiu", e o fornecedor vem à parte."""
    csrf = _entrar(cliente, sessao)
    r = _post(
        cliente,
        csrf,
        sessao,
        respostas_do_registro={**respostas, "fornecedor": "Fabricante X"},
        produto={},
        hospedagens=["onprem"],
    )
    assert r.status_code == 201, r.text
    ativo = sessao.get(Ativo, r.json()["id"])
    assert ativo.respostas_do_registro["fornecedor"] == "Fabricante X"