"""Ajustes pós-teste no localhost, PR C: radar proposto e cadastro do catálogo."""

# ruff: noqa: F401, F811

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_ativos import Ativo, Tecnologia, TecnologiaEvento
from app.dominio.catalogo import conferir_cadastro
from app.dominio.erros import RegraViolada
from tests import apoio_de_ativos as apoio
from tests.test_cadastrar_tecnologia import (
    HOJE,
    LONGE,
    _cache_limpo,
    _cadastrar,
    _corpo,
    _excecao,
    _ligar,
    cliente,
    csrf,
    sessao,
)

_MIGRATION_0027 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0027_proposta_de_radar_sem_manter_no_estendido.sql"
).read_text("utf-8")

PASSOU = (HOJE - timedelta(days=30)).isoformat()


# -- C2: "Manter" nunca é proposto para versão só em estendido --------------------------------


def test_c2_cadastro_so_em_estendido_ja_nasce_evitar(cliente, csrf):
    t = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSOU, fim_suporte_estendido=LONGE)
    esperado = ("estendido", "evitar", "Proposta")
    assert (t["situacao"], t["radar"], t["radar_fonte"]) == esperado


def test_c2_a_0027_corrige_a_proposta_antiga_e_nao_toca_na_decisao(cliente, csrf, sessao):
    proposta = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSOU, fim_suporte_estendido=LONGE)
    decidida = _cadastrar(cliente, csrf, fim_suporte_padrao=PASSOU, fim_suporte_estendido=LONGE)
    suportada = _cadastrar(cliente, csrf)
    # Como ficaram as propostas gravadas antes desta regra, com a fonte de antes da 0049.
    p = sessao.get(Tecnologia, proposta["id"])
    p.radar, p.radar_fonte = "manter", "Proposta Peers"
    d = sessao.get(Tecnologia, decidida["id"])
    d.radar, d.radar_fonte = "manter", "Arquitetura"
    s = sessao.get(Tecnologia, suportada["id"])
    s.radar = "manter"
    sessao.flush()

    sessao.execute(text(_MIGRATION_0027))
    sessao.expire_all()

    assert sessao.get(Tecnologia, proposta["id"]).radar == "evitar"
    assert sessao.get(Tecnologia, decidida["id"]).radar == "manter"
    assert sessao.get(Tecnologia, suportada["id"]).radar == "manter"

# -- C3: só a versão principal, e exclusão de quem ninguém usa ------------------------------

VERSAO_PRINCIPAL = "Cadastre só a versão principal: 2019, não 2019 CU22."


def _conferir(versao):
    conferir_cadastro(
        produto="SQL Server", versao=versao, fonte="site", padrao=None, estendido=None
    )


@pytest.mark.parametrize(
    "versao",
    [
        "2019 CU22",
        "2019 SP1",
        "KB5001234",
        "2019 Update 3",
        "Patch 2",
        "build 1234",
        "15.0.4123",
        "2019cu22",
        "sp2",
        # Revisão do Codex: as variantes coladas ou com hífen e ponto.
        "2019 Update3",
        "Chrome build1234",
        "2019 CU-22",
        "2019 SP.1",
    ],
)
def test_c3_versao_com_marcador_de_atualizacao_e_recusada(versao):
    with pytest.raises(RegraViolada, match="versão principal"):
        _conferir(versao)


@pytest.mark.parametrize(
    "versao", ["2019", "8.0", "3.11", "2022", "S/4HANA 2023", "17", "Java 17", "Spring 6", "Cubo 2"]
)
def test_c3_versao_principal_e_aceita(versao):
    _conferir(versao)


def test_c3_a_api_recusa_a_versao_com_atualizacao(cliente, csrf):
    r = cliente.post("/api/tecnologias", json=_corpo(versao="2019 CU22"), headers=csrf)
    assert r.status_code == 422
    assert r.json()["detalhe"] == VERSAO_PRINCIPAL


def _excluir(cliente, csrf, t, versao=None):
    versao = t["versao_registro"] if versao is None else versao
    return cliente.delete(
        f"/api/tecnologias/{t['id']}", params={"versao_registro": versao}, headers=csrf
    )


def test_c3_tecnologia_sem_ativo_e_excluida_e_fica_no_historico(cliente, csrf, sessao):
    t = _cadastrar(cliente, csrf)
    r = _excluir(cliente, csrf, t)
    assert r.status_code == 204, r.text
    assert t["id"] not in {x["id"] for x in cliente.get("/api/tecnologias").json()}
    # Nada é apagado: a linha fica, inativa, e a exclusão vai ao histórico.
    assert sessao.get(Tecnologia, t["id"]).ativa is False
    eventos = sessao.scalars(
        select(TecnologiaEvento).where(TecnologiaEvento.tecnologia_id == t["id"])
    ).all()
    assert [e.texto for e in eventos] == ["Excluída do catálogo"]


def test_c3_tecnologia_ligada_a_ativo_nao_e_excluida(cliente, csrf, sessao):
    t = _cadastrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    assert _ligar(cliente, csrf, ficha, t).status_code == 200
    r = _excluir(cliente, csrf, t)
    assert r.status_code == 409
    assert r.json()["detalhe"] == "Desligue dos ativos antes."
    assert sessao.get(Tecnologia, t["id"]).ativa is True


def test_c3_excluir_pede_a_bandeira_de_cadastrar(cliente, csrf, sessao):
    t = _cadastrar(cliente, csrf)
    leitura = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _excluir(cliente, leitura, t).status_code == 403


def test_c3_excluir_com_versao_velha_e_409(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    assert _excluir(cliente, csrf, t, versao=t["versao_registro"] + 1).status_code == 409

def test_c3_ligacao_com_ativo_descontinuado_tambem_impede_excluir(cliente, csrf, sessao):
    """Revisão do Codex: a tela não pode oferecer excluir o que o back recusa."""
    t = _cadastrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    assert _ligar(cliente, csrf, ficha, t).status_code == 200
    sessao.get(Ativo, ficha["id"]).situacao = "desativado"
    sessao.flush()
    item = next(x for x in cliente.get("/api/tecnologias").json() if x["id"] == t["id"])
    assert (item["n_ativos"], item["pode_excluir"]) == (0, False)
    # O detalhe diz o mesmo que a lista (revisão do Codex).
    assert cliente.get(f"/api/tecnologias/{t['id']}").json()["pode_excluir"] is False
    assert _excluir(cliente, csrf, t).status_code == 409


def test_c3_tecnologia_nova_pode_ser_excluida(cliente, csrf):
    t = _cadastrar(cliente, csrf)
    item = next(x for x in cliente.get("/api/tecnologias").json() if x["id"] == t["id"])
    assert item["pode_excluir"] is True


def test_c3_excecao_em_tecnologia_excluida_e_409(cliente, csrf, sessao):
    t = _cadastrar(cliente, csrf)
    assert _excluir(cliente, csrf, t).status_code == 204
    ficha = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    r = _excecao(cliente, csrf, ficha, t)
    assert r.status_code == 409
    assert r.json()["detalhe"] == "Esta tecnologia foi excluída do catálogo."


def test_c3_excluir_espera_quem_esta_ligando_a_tecnologia():
    """Revisão do Codex: ligar trava com FOR SHARE; excluir tem de esperar, e não passar junto."""
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session as Sessao

    from app.casos_de_uso import manter_catalogo
    from tests.test_e2e_postgres import URL

    motor = create_engine(URL)
    sufixo = apoio.sufixo()
    with motor.begin() as c:
        tid = c.execute(
            text(
                "insert into tecnologia (tipo, produto, versao, chave_normalizada, fonte_da_data) "
                "values ('banco', :p, '1', :k, 'site') returning id"
            ),
            {"p": f"Banco {sufixo}", "k": f"banco {sufixo}|1"},
        ).scalar_one()
    ligando = motor.connect()
    excluindo = Sessao(bind=motor)
    try:
        transacao = ligando.begin()
        ligando.execute(text("select 1 from tecnologia where id = :t for share"), {"t": tid})
        excluindo.execute(text("set local lock_timeout = '300ms'"))
        with pytest.raises(OperationalError, match="lock timeout"):
            manter_catalogo.excluir(excluindo, tid, 1, SimpleNamespace(id=None))
        transacao.rollback()
    finally:
        excluindo.rollback()
        excluindo.close()
        ligando.close()
        with motor.begin() as c:
            c.execute(text("delete from tecnologia_evento where tecnologia_id = :t"), {"t": tid})
            c.execute(text("delete from tecnologia where id = :t"), {"t": tid})
        motor.dispose()