"""Linhas da coleta lidas como boas e linhas ignoradas com o motivo (CA-471 a CA-475).

Regra pura, sem banco. Valores inventados no formato das colunas reais: nenhum dado de
varredura real entra no repositório.
"""

from __future__ import annotations

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import REJEITADA, Achado, ignorada
from app.dominio.leitores import azure, entra
from app.dominio.leitores.databricks import (
    ARQUIVO_NO_STORAGE,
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


@pytest.mark.parametrize(
    "valor", ["últimos 120 dias", "de 7 a 30 dias", "últimos dias", "-30 dias", "últimos -30 d"]
)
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
    # O executor (aplicativo) também vira o elo do grafo da coleta.
    job, _elo = LeitorDeJobs().ler(linha)
    assert job.dados["execucoes"] == esperado


@pytest.mark.parametrize("valor", ["12.5", "1.000", "1.000.0", ".0"])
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
    "grupo",
    [
        "vendas.aegea.com.br",
        "rg.vendas.net",
        "intranet.local",
        "10.0.0.4",
        "rg.10.1.2.3",
        "rg.contoso.de",
        "servidor.com.mx",
        "api.azure.dev",
        "servidor.com.",
        "rg.contoso.xyz",
        "servidor.online",
        "api.azure.tech",
        "api.contoso.bank",
    ],
)
def test_ca474_grupo_com_cara_de_dominio_ou_ip_segue_recusado(grupo):
    with pytest.raises(RegraViolada) as erro:
        azure.ler_recurso("az_recursos_todos", {**RECURSO, "resourceGroup": grupo})
    assert grupo not in str(erro.value)


# -- CA-475: a linha ignorada de propósito conta à parte, com o motivo --------------

MOVIMENTO = {"plataforma": "DataFactory", "fabrica": "adf-dados", "pipeline": "pl_mestre",
             "atividade": "chama_filho", "tipoAtividade": "ExecutePipeline",
             "sentido": "chama pipeline",
             "dataset": "", "objeto": "", "servicoVinculado": "", "tipoServico": "", "alvo": ""}
DEPENDENCIA = {"workspace": "ws", "componente": "appi-vendas", "origem": "app-vendas",
               "tipo": "SQL", "alvo": "10.20.30.40:1433", "chamadas": "7", "falhas": "0",
               "primeiro": "", "ultimo": ""}


def _ler(tipo: str, linha: dict[str, str]) -> list:
    leitores = azure.LEITORES_DA_AZURE | entra.LEITORES_DO_ENTRA
    return list(leitores[tipo].ler(linha))


def test_ca475_linhagem_so_com_arquivo_no_storage_e_ignorada():
    linha = _linhagem("", "")
    assert LeitorDeLinhagem().ler(linha) == [ignorada(ARQUIVO_NO_STORAGE)]


def test_ca475_linhagem_com_tabela_marcada_path_e_lida_e_sem_eventos_e_rejeitada():
    com_tabela = {**_linhagem("", ""), "origem": "c.s.t"}  # origemTipo "PATH"
    assert "tabela:c.s.t" in _chaves(LeitorDeLinhagem().ler(com_tabela))
    sem_eventos = {**_linhagem("", ""), "qtdEventos": "x"}
    assert LeitorDeLinhagem().ler(sem_eventos) == [REJEITADA]


def test_ca475_linhagem_sem_tabela_e_sem_caminho_segue_rejeitada():
    linha = _linhagem("", "", origemTipo="TABLE", destinoTipo="TABLE", origemCaminho="")
    assert LeitorDeLinhagem().ler(linha) == [REJEITADA]


@pytest.mark.parametrize("sentido", ["chama pipeline", "Chama Pipeline", ""])
def test_ca475_pipeline_chamando_pipeline_sem_destino_e_ignorado(sentido):
    # O `sentido` da coleta real é "chama pipeline"; vazio também vale.
    linha = {**MOVIMENTO, "sentido": sentido}
    assert _ler("az_dados_movimentos", linha) == [ignorada(azure.PIPELINE_SEM_DESTINO)]


def test_ca475_movimento_sem_destino_de_outra_atividade_ou_sem_fabrica_segue_rejeitado():
    # Outra atividade sem alvo, ou sem a fábrica, segue rejeitada.
    assert _ler("az_dados_movimentos", {**MOVIMENTO, "tipoAtividade": "Copy"}) == [REJEITADA]
    assert _ler("az_dados_movimentos", {**MOVIMENTO, "fabrica": ""}) == [REJEITADA]
    # Com alvo escrito (mesmo só IP), ou com sentido desconhecido, não é pipeline sem destino.
    assert _ler("az_dados_movimentos", {**MOVIMENTO, "alvo": "10.0.0.9"}) == [REJEITADA]
    assert _ler("az_dados_movimentos", {**MOVIMENTO, "sentido": "leitrua"}) == [REJEITADA]


@pytest.mark.parametrize(
    ("tipo", "nome"),
    [
        ("Microsoft.Network/networkInterfaces", "vm-vendas.nic01"),
        ("Microsoft.Network/privateDnsZones", "privatelink.blob.core.windows.net"),
        ("Microsoft.Compute/virtualMachines/extensions", "vm-vendas/Microsoft.Insights.Agent"),
        ("Microsoft.Compute/snapshots", "disco.snap.2026"),
        ("Microsoft.HybridCompute/machines/extensions", "srv-x/AzureMonitor.Agent"),
        ("Microsoft.Compute/sshPublicKeys", "chave.deploy"),
        ("Microsoft.Compute/galleries/images/versions", "1.0.3"),
    ],
)
def test_ca475_recurso_auxiliar_com_ponto_no_nome_e_ignorado(tipo, nome):
    linha = {**RECURSO, "type": tipo, "name": nome}
    assert _ler("az_recursos_todos", linha) == [ignorada(azure.RECURSO_AUXILIAR)]


def test_ca475_recurso_auxiliar_sem_grupo_segue_rejeitado():
    linha = {**RECURSO, "type": "Microsoft.Compute/snapshots", "name": "d.snap",
             "resourceGroup": ""}
    assert _ler("az_recursos_todos", linha) == [REJEITADA]


def test_ca475_recurso_comum_com_ponto_no_nome_segue_rejeitado():
    linha = {**RECURSO, "name": "app.vendas.com.br"}
    assert _ler("az_recursos_todos", linha) == [REJEITADA]


@pytest.mark.parametrize("alvo", ["10.20.30.40:1433", "10.0.0.1 | 10.0.0.2", "[2001:db8::1]:443"])
def test_ca475_dependencia_com_destino_so_ip_e_ignorada(alvo):
    linha = {**DEPENDENCIA, "alvo": alvo}
    assert _ler("az_appinsights_dependencias_30d", linha) == [ignorada(azure.DESTINO_SO_IP)]


def test_ca475_dependencia_sem_destino_ou_sem_origem_segue_rejeitada():
    assert _ler("az_appinsights_dependencias_30d", {**DEPENDENCIA, "alvo": ""}) == [REJEITADA]
    sem_origem = {**DEPENDENCIA, "origem": "", "componente": ""}
    assert _ler("az_appinsights_dependencias_30d", sem_origem) == [REJEITADA]
    sem_chamadas = {**DEPENDENCIA, "chamadas": "abc"}
    assert _ler("az_appinsights_dependencias_30d", sem_chamadas) == [REJEITADA]


def test_ca475_alvo_entre_colchetes_nao_vira_nome_de_recurso():
    assert azure.nomes_do_alvo("[app-vendas]:443") == ()


def test_ca475_login_sem_nome_do_aplicativo_e_ignorado():
    linha = {**SIGNIN, "appDisplayName": "  "}
    assert _ler("entra_signins_por_aplicacao_30d", linha) == [
        ignorada(entra.LOGIN_SEM_APLICATIVO)
    ]
    com_email = {**SIGNIN, "appDisplayName": "fulana@empresa.com"}
    assert _ler("entra_signins_por_aplicacao_30d", com_email) == [REJEITADA]
    for errado in ({"signInsComSucesso": "x"}, {"periodo": "últimos 120 dias"}):
        linha = {**SIGNIN, "appDisplayName": "", **errado}
        assert _ler("entra_signins_por_aplicacao_30d", linha) == [REJEITADA]