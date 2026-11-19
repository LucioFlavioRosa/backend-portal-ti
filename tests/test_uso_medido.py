"""Varreduras na plataforma, V3: o uso medido pela ficha e pela varredura (cenários 14 a 17)."""

# ruff: noqa: F401, F811

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import Ativo, AtivoAuditoria, UsoDoAtivo
from app.casos_de_uso import medir_uso
from app.dominio.erros import RegraViolada
from app.dominio.relogio import RelogioDoSistema
from app.dominio.uso import Medicao
from app.dominio.varredura import Resultado
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

# O "hoje" do portal, e não o da máquina: em Brasília depois das 21h, `date.today()` ainda
# é a véspera da data em UTC que o portal usa, e os testes de data falhavam nessa janela.
HOJE = RelogioDoSistema().hoje()


@pytest.fixture(autouse=True)
def _relogio_parado(monkeypatch):
    # O portal lê o relógio a cada pedido; parado em HOJE, a meia-noite UTC no meio da suíte
    # não deixa as datas do teste um dia atrás.
    monkeypatch.setattr(RelogioDoSistema, "hoje", lambda _self: HOJE)


def _uso(cliente, csrf, a, versao=0, **corpo):
    corpo.setdefault("sem_uso_90d", False)
    return cliente.put(f"/api/ativos/{a['id']}/uso", json={"versao": versao, **corpo}, headers=csrf)


def _varredura(sem_uso=False, acessos=None, em=HOJE, fonte="databricks"):
    return Medicao(
        pessoas_que_usam=None,
        acessos_30d=acessos,
        sem_uso_90d=sem_uso,
        medido_em=em,
        origem="varredura",
        fonte=fonte,
    )


def _divergencia(ficha):
    return [d for d in ficha["divergencias"] if d["id"] == "uso-situacao"]


def test_ficha_sem_medicao_traz_uso_nulo(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    assert cliente.get(f"/api/ativos/{a['id']}").json()["uso"] is None


def test_gravar_pela_ficha_e_declarada_com_hoje(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _uso(cliente, csrf, a, pessoas_que_usam=40, acessos_30d=900)
    assert r.status_code == 200, r.text
    uso = r.json()["uso"]
    assert uso == {
        "pessoas_que_usam": 40,
        "acessos_30d": 900,
        "sem_uso_90d": False,
        "medido_em": HOJE.isoformat(),
        "origem": "declarada",
        "fonte": None,
        "antiga": False,
        "versao": 1,
    }
    assert r.json()["versao"] == a["versao"], "o uso não mexe na versão do ativo"
    assert r.json()["completude"] == a["completude"], "nem na completude"


def test_acesso_no_mes_e_sem_uso_e_422(cliente, csrf, area):
    """Cenário 14."""
    a = _ativo(cliente, csrf, area)
    r = _uso(cliente, csrf, a, acessos_30d=10, sem_uso_90d=True)
    assert r.status_code == 422
    assert "teve acessos nos últimos 30 dias" in r.json()["detalhe"]


def test_data_no_futuro_e_422(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    r = _uso(cliente, csrf, a, medido_em=(HOJE + timedelta(days=1)).isoformat())
    assert r.status_code == 422


def test_versao_antiga_e_409(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    assert _uso(cliente, csrf, a).status_code == 200
    assert _uso(cliente, csrf, a, versao=0).status_code == 409


def test_em_producao_sem_uso_recente_abre_divergencia(cliente, csrf, area):
    """Cenário 15: medido há 10 dias."""
    a = _ativo(cliente, csrf, area)
    medido = HOJE - timedelta(days=10)
    r = _uso(cliente, csrf, a, sem_uso_90d=True, medido_em=medido.isoformat())
    [d] = _divergencia(r.json())
    assert d["descricao"] == (
        f"A medição de {medido:%d/%m/%Y} indica que ele está sem uso há mais de 90 dias, "
        "mas a situação é Em produção."
    )
    assert [o["id"] for o in d["opcoes_de_correcao"]] == ["substituicao"]

    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/uso-situacao/correcao",
        json={"opcao": "substituicao"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["situacao"] == "substituicao"
    assert not _divergencia(r.json())


def test_medicao_de_150_dias_nao_diverge_nem_e_antiga(cliente, csrf, area):
    """Cenário 16."""
    a = _ativo(cliente, csrf, area)
    medido = HOJE - timedelta(days=150)
    r = _uso(cliente, csrf, a, sem_uso_90d=True, medido_em=medido.isoformat())
    assert not _divergencia(r.json())
    assert r.json()["uso"]["antiga"] is False
    medido = HOJE - timedelta(days=181)
    r = _uso(cliente, csrf, a, versao=1, sem_uso_90d=True, medido_em=medido.isoformat())
    assert r.json()["uso"]["antiga"] is True


def test_varredura_mais_velha_nao_substitui_a_declarada(cliente, csrf, area, sessao):
    """Cenário 17: declarada três dias atrás; a varredura coletou duas semanas atrás."""
    a = _ativo(cliente, csrf, area)
    declarada = HOJE - timedelta(days=3)
    r = _uso(cliente, csrf, a, acessos_30d=50, medido_em=declarada.isoformat())
    assert r.status_code == 200
    ativo = sessao.get(Ativo, a["id"])
    velha = _varredura(acessos=3, em=HOJE - timedelta(days=14))
    assert medir_uso.registrar_da_varredura(sessao, ativo, velha) is Resultado.IGUAL
    u = sessao.get(UsoDoAtivo, a["id"])
    assert (u.origem, u.acessos_30d) == ("declarada", 50)

    nova = _varredura(acessos=7, em=HOJE - timedelta(days=1))
    assert medir_uso.registrar_da_varredura(sessao, ativo, nova) is Resultado.SUBSTITUIU
    assert medir_uso.registrar_da_varredura(sessao, ativo, nova) is Resultado.IGUAL
    u = sessao.get(UsoDoAtivo, a["id"])
    assert (u.origem, u.fonte, u.acessos_30d) == ("varredura", "databricks", 7)
    legenda = cliente.get(f"/api/ativos/{a['id']}").json()["uso"]
    assert (legenda["origem"], legenda["fonte"]) == ("varredura", "databricks")

def test_varredura_incoerente_e_recusada(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    with pytest.raises(RegraViolada):
        medir_uso.registrar_da_varredura(
            sessao, sessao.get(Ativo, a["id"]), _varredura(sem_uso=True, acessos=10)
        )


def test_a_medicao_anterior_vai_para_o_historico(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    _uso(cliente, csrf, a, acessos_30d=10)
    _uso(cliente, csrf, a, versao=1, acessos_30d=20)
    mudancas = sessao.scalars(
        select(AtivoAuditoria).where(
            AtivoAuditoria.ativo_id == a["id"],
            AtivoAuditoria.tabela == "uso_do_ativo",
            AtivoAuditoria.campo == "acessos_30d",
        )
    ).all()
    assert [(m.valor_anterior, m.valor_novo) for m in mudancas] == [("10", "20")]


def test_filtro_sem_uso_na_base(cliente, csrf, area):
    parado = _ativo(cliente, csrf, area)
    ativo = _ativo(cliente, csrf, area)
    _uso(cliente, csrf, parado, sem_uso_90d=True)
    _uso(cliente, csrf, ativo, acessos_30d=5)
    ids = {x["id"] for x in cliente.get("/api/ativos?sem_uso_90d=true").json()}
    assert parado["id"] in ids and ativo["id"] not in ids


def test_quem_nao_edita_nao_grava_o_uso(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    alheio = apoio.entra(cliente, apoio.usuario_com_papel(sessao, "responsavel", irrestrito=False))
    assert _uso(cliente, alheio, a).status_code == 403



def test_contagem_acima_do_limite_e_422(cliente, csrf, area):
    """Revisão do V3: a coluna é inteiro de 32 bits."""
    a = _ativo(cliente, csrf, area)
    assert _uso(cliente, csrf, a, pessoas_que_usam=2_147_483_648).status_code == 422


def test_inicio_lista_quem_esta_sem_uso(cliente, csrf, area):
    parado = _ativo(cliente, csrf, area)
    _uso(cliente, csrf, parado, sem_uso_90d=True)
    sinais = cliente.get("/api/inicio").json()["sinais"]
    [s] = [s for s in sinais if s["chave"] == "sem_uso_90d"]
    assert parado["id"] in s["ids"]