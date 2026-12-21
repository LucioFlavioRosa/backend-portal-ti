"""Linhas boas que os leitores recusavam e linhas ignoradas de propósito (CA-471 a CA-475).

Regra pura, sem banco. Valores inventados no formato das colunas reais: nenhum dado de
varredura real entra no repositório.
"""

from __future__ import annotations

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import REJEITADA, Achado
from app.dominio.leitores import azure, entra
from app.dominio.leitores.databricks import (
    LeitorDeJobs,
    LeitorDeLinhagem,
    LeitorDeTabelas,
    LeitorDeUso,
)

APP = "7f257308-e006-4eaf-8fc6-f40b40cfb18c"
ACENTUADA = "comercial.vendas.operação_diária"


def _tabela(nome: str) -> dict[str, str]:
    catalogo, schema, tabela = nome.split(".")
    return {"catalogo": catalogo, "schema": schema, "tabela": tabela, "nomeCompleto": nome,
            "tipo": "MANAGED", "atualizadoEm": "2026-10-03T10:00:00Z"}


def _uso(nome: str) -> dict[str, str]:
    return {"tabela": nome, "usuario": APP, "acao": "SELECT", "qtdAcessos": "4",
            "ultimoAcesso": "2026-11-01T08:00:00Z"}


def _linhagem(origem: str, destino: str, **extra: str) -> dict[str, str]:
    return {"origem": origem, "origemTipo": "TABLE" if origem else "PATH",
            "origemCaminho": "" if origem else "abfss://raw@conta.dfs.core.windows.net/x",
            "destino": destino, "destinoTipo": "TABLE" if destino else "PATH",
            "tipoEntidade": "JOB", "entityId": "101", "qtdEventos": "5",
            "ultimoEvento": "2026-11-02T03:00:00Z", **extra}


def _chaves(itens) -> set[str]:
    return {x.chave for x in itens if isinstance(x, Achado)}

SIGNIN = {
    "appDisplayName": "Portal Comercial",
    "signInsComSucesso": "10",
    "signInsComFalha": "2",
    "percentualSucesso": "83",
    "periodo": "últimos 30 dias",
}


@pytest.mark.parametrize(
    ("valor", "dias"),
    [("últimos 30 dias", 30), ("Últimos 7 dias", 7), ("last 90 days", 90), ("D30", 30)],
)
def test_ca471_periodo_com_texto_em_volta_e_lido_pelos_dias(valor, dias):
    assert entra.periodo_em_dias(valor) == dias


@pytest.mark.parametrize("valor", ["últimos 120 dias", "de 7 a 30 dias", "últimos dias"])
def test_ca471_periodo_fora_de_1_a_90_ou_ambiguo_segue_recusado(valor):
    with pytest.raises(RegraViolada):
        entra.periodo_em_dias(valor)


def test_ca471_linha_de_login_com_periodo_por_extenso_entra():
    (achado,) = entra.LEITORES_DO_ENTRA["entra_signins_por_aplicacao_30d"].ler(SIGNIN)
    assert achado.dados == {"periodo_dias": "030", "sucesso": 10, "falha": 2}


def test_ca472_tabela_com_acento_e_lida_nas_tres_fontes_do_databricks():
    chave = f"tabela:{ACENTUADA}"
    assert chave in _chaves(LeitorDeTabelas().ler(_tabela(ACENTUADA)))
    assert chave in _chaves(LeitorDeUso().ler(_uso(ACENTUADA)))
    assert chave in _chaves(LeitorDeLinhagem().ler(_linhagem(ACENTUADA, "comercial.vendas.b")))


@pytest.mark.parametrize("parte", ["a{b}", "a+b", "a=b", "a:b", "a b"])
def test_ca472_nome_com_simbolo_segue_recusado(parte):
    assert LeitorDeTabelas().ler(_tabela(f"c.s.{parte}")) == [REJEITADA]


@pytest.mark.parametrize(("valor", "esperado"), [("12.0", 12), ("12", 12), ("0.00", 0)])
def test_ca473_execucoes_com_casa_decimal_zero_valem_o_inteiro(valor, esperado):
    linha = {"jobId": "1", "job": "carga", "executaComo": APP, "execucoes90d": valor,
             "ultimaExecucao": "2026-11-03T01:00:00Z", "ultimoResultado": "SUCCESS"}
    (job,) = LeitorDeJobs().ler(linha)
    assert job.dados["execucoes"] == esperado


@pytest.mark.parametrize("valor", ["12.5", "1.000.0", ".0"])
def test_ca473_execucoes_com_fracao_seguem_recusadas(valor):
    linha = {"jobId": "1", "job": "carga", "executaComo": APP, "execucoes90d": valor}
    assert LeitorDeJobs().ler(linha) == [REJEITADA]


RECURSO = {"id": "/x/y", "name": "app-vendas", "type": "Microsoft.Web/sites", "kind": "app",
           "location": "brazilsouth", "resourceGroup": "rg-vendas-prd", "subscriptionId": "s1",
           "tagAmbiente": "", "tagAplicacao": "", "tagsJson": "{}"}


@pytest.mark.parametrize("grupo", ["rg.vendas.prd", "RG_Vendas.v2", "rg-dados.bronze"])
def test_ca474_grupo_de_recursos_com_ponto_e_lido(grupo):
    r = azure.ler_recurso("az_recursos_todos", {**RECURSO, "resourceGroup": grupo})
    assert r.grupo == grupo


@pytest.mark.parametrize(
    "grupo", ["vendas.aegea.com.br", "rg.vendas.net", "intranet.local", "10.0.0.4", "rg.10.1.2.3"]
)
def test_ca474_grupo_com_cara_de_dominio_ou_ip_segue_recusado(grupo):
    with pytest.raises(RegraViolada) as erro:
        azure.ler_recurso("az_recursos_todos", {**RECURSO, "resourceGroup": grupo})
    assert grupo not in str(erro.value)