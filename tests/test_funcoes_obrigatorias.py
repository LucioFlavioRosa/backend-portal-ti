# ruff: noqa: F811  (as fixtures vêm de test_reclassificacao e reaparecem como parâmetros)
"""Para que serve (funções de negócio) é obrigatório no registro e na ficha de quem não é
componente. Ativo antigo sem função fica "Faltando", mas continua sendo concluído,
reclassificado e aprovado."""

from sqlalchemy import delete

from app.banco.tabelas_ativos import AtivoFuncao
from tests import apoio_de_ativos as apoio
from tests.test_reclassificacao import (  # noqa: F401
    MERCADO,
    SEM_SABER,
    TRIAGEM,
    _arquitetura,
    _cache_limpo,
    _corpo,
    _decidir,
    _ficha,
    area,
    cliente,
    csrf,
    sessao,
)

FALTA_FUNCAO = "Escolha ao menos uma função de negócio no Mapa de Capabilities."
COMPONENTE = {"campo": "nao", "dentro": "nao", "uso": "b"}


def _sem_funcoes(sessao, a) -> None:
    """Como os ativos antigos, registrados quando a função era opcional."""
    sessao.execute(delete(AtivoFuncao).where(AtivoFuncao.ativo_id == a["id"]))
    sessao.flush()


def _linha(ficha: dict, chave: str) -> dict:
    return next(c for c in ficha["camada_1"] if c["chave"] == chave)


def test_ficha_antiga_sem_funcao_mostra_faltando_e_pendencia(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    _sem_funcoes(sessao, a)
    f = _ficha(cliente, a)
    assert _linha(f, "funcoes")["situacao"] == "falta"
    assert any(p["chave"] == "funcoes" for p in f["pendencias"])


def test_concluir_ativo_antigo_sem_funcao(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER)
    _sem_funcoes(sessao, a)
    corpo = _corpo(area)
    corpo.pop("justificativa")
    r = cliente.post(f"/api/ativos/{a['id']}/classificacao", json=corpo, headers=csrf)
    assert r.status_code == 200, r.text


def test_reclassificar_e_aprovar_ativo_antigo_sem_funcao(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    _sem_funcoes(sessao, a)
    r = cliente.post(f"/api/ativos/{a['id']}/reclassificacoes", json=_corpo(area), headers=csrf)
    assert r.status_code == 201, r.text
    pid = r.json()["reclassificacao_pendente"]["id"]
    r = _decidir(cliente, _arquitetura(cliente, sessao), pid)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["funcoes"] == []


def test_editar_outro_campo_de_ativo_antigo_sem_funcao(cliente, csrf, area, sessao):
    a = apoio.registrar(cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=MERCADO)
    _sem_funcoes(sessao, a)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": _ficha(cliente, a)["versao"], "tolerancia": "1 dia útil"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text


def test_componente_pode_ficar_sem_funcao_na_ficha(cliente, csrf, area):
    a = apoio.registrar(
        cliente, csrf, area.id, triagem=TRIAGEM, respostas_do_registro=COMPONENTE, funcoes=[]
    )
    r = cliente.put(
        f"/api/ativos/{a['id']}/funcoes",
        json={"versao": a["versao"], "funcoes": [], "funcoes_confirmadas": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert _linha(r.json(), "funcoes")["situacao"] == "na"


def test_natureza_nao_sabida_tambem_exige_funcao(cliente, csrf, area):
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            area.id, triagem=TRIAGEM, respostas_do_registro=SEM_SABER, funcoes=[]
        ),
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == FALTA_FUNCAO
