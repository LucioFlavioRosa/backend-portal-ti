"""Leitores da Azure e do Entra ID (etapa 3 das varreduras brutas): regra pura, sem banco.

Arquivos sintéticos com a forma dos reais (`;`, BOM, aspas), cheios de host, IP, e-mail e dono
nas colunas que nunca podem ser gravadas.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date

import pytest

from app.dominio.detalhes_da_varredura import contagens, texto_do_evento
from app.dominio.erros import RegraViolada
from app.dominio.leitores import azure, entra
from app.dominio.leitores.coleta_azure_entra import ColetaAzureEntra
from app.dominio.leitores.indice_da_coleta import Achado, IndiceDaColeta
from app.dominio.login import LoginDaColeta

COLETA = date(2026, 12, 9)
GUID_A = "7f257308-e006-4eaf-8fc6-f40b40cfb18c"
GUID_B = "0d3c1a2b-1111-4222-8333-944455556666"

RECURSOS = (
    '﻿"id";"name";"type";"kind";"location";"resourceGroup";"subscriptionId";"skuName";'
    '"skuTier";"temIdentidadeGerenciada";"tagAmbiente";"tagAplicacao";"tagDono";'
    '"tagCentroCusto";"qtdTags";"tagsJson"\r\n'
    '"/subscriptions/s1/resourceGroups/rg-comercial-prd/providers/Microsoft.Web/sites/app-comercial";'
    '"app-comercial";"Microsoft.Web/sites";"app";"brazilsouth";"rg-comercial-prd";"s1";"P1v3";'
    '"PremiumV3";"True";"Produção";"SCAE";"joao.silva@aegea.com.br";"CC-10";"4";'
    '"{""dono"":""joao.silva@aegea.com.br""}"\r\n'
    '"/subscriptions/s1/x/sql-comercial";"sql-comercial";"Microsoft.Sql/servers/databases";"";'
    '"brazilsouth";"rg-comercial-prd";"s1";"";"";"False";"";"";"maria@aegea.com.br";"";"0";"{}"\r\n'
    '"/subscriptions/s1/x/kv";"kv-comercial";"Microsoft.KeyVault/vaults";"";"eastus2";'
    '"rg-comercial-prd";"s1";"";"";"False";"hml";"";"";"";"0";"{}"\r\n'
)
VMS = (
    '﻿"id";"name";"location";"resourceGroup";"subscriptionId";"tamanho";"sistemaOperacional";'
    '"imagemPublisher";"imagemOffer";"imagemSku";"estadoEnergia";"nomeComputador";"tags"\r\n'
    '"/x/vm1";"vm-sap-01";"brazilsouth";"rg-sap";"s1";"D4s";"Linux";"";"";"";"running";'
    '"SRVSAP01.aegea.local";"{""Aplicação"":""SAP"",""Ambiente"":""PRD"",""Dono"":""ana@x.com""}"\r\n'
)
WEB_APPS = (
    '﻿"id";"name";"kind";"location";"resourceGroup";"subscriptionId";"estado";"hostPadrao";'
    '"httpsOnly";"stackLinux";"stackWindows";"planoId";"hostnamesHabilitados";"tags"\r\n'
    '"/x/app";"app-comercial";"app";"brazilsouth";"rg-comercial-prd";"s1";"Running";'
    '"app-comercial.azurewebsites.net";"True";"";"";"";"comercial.aegea.com.br|10.0.0.4";"{}"\r\n'
)
MOVIMENTOS = (
    '﻿"plataforma";"fabrica";"pipeline";"atividade";"tipoAtividade";"sentido";"dataset";'
    '"objeto";"servicoVinculado";"tipoServico";"alvo"\r\n'
    '"DataFactory";"adf-dados";"pl_carga";"copia";"Copy";"leitura";"ds";"dbo.t";"ls_sql";'
    '"AzureSqlDatabase";"sql-comercial.database.windows.net"\r\n'
    '"DataFactory";"adf-dados";"pl_carga";"grava";"Copy";"escrita";"ds";"x";"ls_st";'
    '"AzureBlobStorage";"https://stsap.blob.core.windows.net/"\r\n'
)
APPINSIGHTS = (
    '﻿"workspace";"componente";"origem";"tipo";"alvo";"chamadas";"falhas";"primeiro";'
    '"ultimo"\r\n'
    '"ws";"appi-comercial";"app-comercial";"HTTP";"https://vm-sap-01:8443/api?x=1";"1234";"5";'
    '"2026-11-10";"2026-12-08"\r\n'
    '"ws";"appi-comercial";"app-comercial";"SQL";"10.1.2.3 | banco";"7";"0";"";""\r\n'
)
MENSAGERIA = (
    '﻿"plataforma";"namespace";"entidade";"tipoEntidade";"consumidores";"regrasDeAcesso";'
    '"resourceGroup";"assinatura"\r\n'
    '"ServiceBus";"sb-comercial";"pedidos";"topic";"SAP|$Default|portal-x";"Send";'
    '"rg-comercial-prd";"s1"\r\n'
)
LOGICAPPS = (
    '﻿"plataforma";"fluxo";"estado";"papel";"etapa";"conector";"alvo";"operacao";"sentido";'
    '"resourceGroup";"assinatura"\r\n'
    '"LogicApps";"la-integra";"Enabled";"acao";"HTTP";"http";"https://app-comercial.azurewebsites'
    '.net/pedidos";"POST";"escrita";"rg-integra";"s1"\r\n'
)
PRINCIPAIS = (
    '﻿"objectId";"appId";"displayName";"tipo";"habilitado";"publicadoPelaMicrosoft";'
    '"origemDoApp";"publisher";"verifiedPublisher";"signInAudience";"ssoMode";"exigeAtribuicao";'
    '"homepage";"loginUrl";"replyUrls";"servicePrincipalNames";"tags";"qtdSegredos";'
    '"segredoMaisProximoExpira";"qtdCertificados";"certMaisProximoExpira";"criadoEm";"notas"\r\n'
    f'"o1";"{GUID_A}";"Portal  Comercial";"Application";"True";"False";"tenant";"";"";"";"";"";'
    '"https://comercial.aegea.com.br";"";"";"";"";"0";"";"0";"";"2024-01-01";"dono: x@y.com"\r\n'
    f'"o2";"{GUID_B}";"Microsoft Teams";"Application";"True";"True";"";"";"";"";"";"";"";"";"";'
    '"";"";"0";"";"0";"";"";""\r\n'
)
SIGNINS = (
    '﻿"appDisplayName";"signInsComSucesso";"signInsComFalha";"percentualSucesso";"periodo"\r\n'
    '"Portal Comercial";"1.234";"12";"99";"D30"\r\n'
    '"Desconhecido";"5";"0";"100";"D30"\r\n'
)
ULTIMA = (
    '﻿"appId";"ultimoSignIn";"ultimoSignInDelegado_comoCliente";'
    '"ultimoSignInDelegado_comoRecurso";"ultimoSignInAppOnly_comoCliente";'
    '"ultimoSignInAppOnly_comoRecurso"\r\n'
    f'"{GUID_A}";"2026-12-08T10:22:33Z";"";"";"";""\r\n'
    f'"{GUID_B}";"";"";"";"";""\r\n'
)
PROIBIDOS = (
    "joao.silva",
    "maria@",
    "ana@",
    "aegea.com.br",
    "SRVSAP01",
    "azurewebsites",
    "10.0.0.4",
    "10.1.2.3",
    "database.windows.net",
    "blob.core",
    "8443",
    "x@y.com",
    "/subscriptions",
    "CC-10",
)


def linhas(conteudo: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(conteudo.lstrip("﻿")), delimiter=";"))


def cabecalho(conteudo: str) -> set[str]:
    return set(next(csv.reader(io.StringIO(conteudo.lstrip("﻿")), delimiter=";")))


# -- reconhecimento --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("conteudo", "tipo"),
    [
        (RECURSOS, "az_recursos_todos"),
        (VMS, "az_vms"),
        (WEB_APPS, "az_web_apps"),
        (MOVIMENTOS, "az_dados_movimentos"),
        (APPINSIGHTS, "az_appinsights_dependencias_30d"),
        (MENSAGERIA, "az_mensageria"),
        (LOGICAPPS, "az_logicapps_conectores"),
        (PRINCIPAIS, "entra_service_principals"),
        (SIGNINS, "entra_signins_por_aplicacao_30d"),
        (ULTIMA, "entra_sp_ultima_atividade"),
    ],
)
def test_cada_arquivo_e_reconhecido_por_um_cabecalho_so(conteudo, tipo):
    colunas = cabecalho(conteudo)
    todos = {**azure.RECONHECE, **entra.RECONHECE}
    assert [t for t, exigidas in todos.items() if exigidas <= colunas] == [tipo]


def test_os_arquivos_de_ligacao_e_login_vem_depois_dos_que_montam_o_indice():
    assert {t for t, o in {**azure.ORDEM, **entra.ORDEM}.items() if o == 0} == {
        *azure.ARQUIVOS_DE_RECURSO,
        "entra_service_principals",
    }


# -- recursos (CA-463) -----------------------------------------------------------------------


def test_ca463_recurso_le_tipo_grupo_regiao_tag_e_ambiente():
    app, sql, kv = (azure.ler_recurso("az_recursos_todos", x) for x in linhas(RECURSOS))
    assert (app.objeto, app.nome, app.grupo, app.regiao) == (
        "web_app",
        "app-comercial",
        "rg-comercial-prd",
        "brazilsouth",
    )
    assert (app.tag_aplicacao, app.ambiente) == ("SCAE", "prd")
    assert app.chaves() == (
        ("azure_tag_aplicacao", "SCAE"),
        ("azure_grupo_de_recursos", "rg-comercial-prd"),
    )
    assert app.nome_de_sistema() == ("SCAE", ("azure_tag_aplicacao", "SCAE"))
    grupo = ("azure_grupo_de_recursos", "rg-comercial-prd")
    assert sql.objeto == "banco" and sql.chaves() == (grupo,)
    assert sql.nome_de_sistema() == ("rg-comercial-prd", grupo)
    assert (kv.objeto, kv.ambiente, kv.detalhe) == (
        "recurso",
        "qas",
        "Região eastus2 · microsoft.keyvault/vaults",
    )


def test_ca463_arquivo_do_tipo_le_a_tag_do_json_sem_ler_o_dono_nem_o_computador():
    vm = azure.ler_recurso("az_vms", linhas(VMS)[0])
    assert (vm.objeto, vm.tag_aplicacao, vm.ambiente) == ("vm", "SAP", "prd")
    assert "SRVSAP01" not in json.dumps(vm.__dict__) and "ana@" not in json.dumps(vm.__dict__)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [("name", ""), ("name", "maria@aegea.com.br"), ("name", "srv 10.0.0.1"), ("resourceGroup", "")],
)
def test_ca463_recurso_sem_nome_ou_com_contato_no_nome_e_recusado_sem_repetir_o_valor(campo, valor):
    campos = {**linhas(RECURSOS)[0], campo: valor}
    with pytest.raises(RegraViolada) as erro:
        azure.ler_recurso("az_recursos_todos", campos)
    assert not valor or valor not in str(erro.value)


def test_ca463_tag_com_email_nao_vira_chave():
    campos = {**linhas(RECURSOS)[0], "tagAplicacao": "fulano@aegea.com.br"}
    r = azure.ler_recurso("az_recursos_todos", campos)
    assert r.tag_aplicacao is None
    assert r.chaves() == (("azure_grupo_de_recursos", "rg-comercial-prd"),)


def test_ca463_o_mesmo_recurso_em_dois_arquivos_conta_uma_vez():
    coleta = ColetaAzureEntra()
    coleta.recurso("a1", azure.ler_recurso("az_web_apps", linhas(WEB_APPS)[0]))
    coleta.recurso("a1", azure.ler_recurso("az_recursos_todos", linhas(RECURSOS)[0]))
    (r,) = coleta.ativos["a1"].recursos.values()
    assert (r.tag_aplicacao, r.ambiente, r.tipo_arm) == ("SCAE", "prd", "microsoft.web/sites")


def test_ca463_evidencia_e_evento_contam_os_recursos_por_tipo():
    rs = [azure.ler_recurso("az_recursos_todos", x) for x in linhas(RECURSOS)]
    assert azure.evidencia_da_hospedagem(rs) == (
        "3 recursos na Azure (1 web app, 1 banco, 1 outro recurso)"
    )
    c = contagens((r.objeto for r in rs), "azure")
    assert c == {"web_app": 1, "vm": 0, "banco": 1, "aks": 0, "storage": 0, "recurso": 1}
    assert texto_do_evento(COLETA, c, "azure") == (
        "Detalhes da Azure atualizados (coleta de 09/12/2026: 1 web app, 1 banco, 1 outro recurso)"
    )


def test_o_evento_do_databricks_continua_igual():
    c = contagens(["schema", "tabela", "tabela"])
    assert texto_do_evento(COLETA, c) == (
        "Detalhes do Databricks atualizados (coleta de 09/12/2026: 1 schema, 2 tabelas)"
    )


def test_grupo_curto_ganha_prefixo_para_caber_na_ligacao():
    campos = {**linhas(RECURSOS)[0], "resourceGroup": "rg"}
    assert azure.ler_recurso("az_recursos_todos", campos).ligacao == "grupo rg"


# -- ligações (CA-464) -----------------------------------------------------------------------


def test_ca464_alvo_vira_nomes_de_recurso_sem_esquema_porta_caminho_nem_consulta():
    assert azure.nomes_do_alvo("https://vm-sap-01:8443/api?x=1") == ("vm-sap-01",)
    assert azure.nomes_do_alvo("sql-comercial.database.windows.net | banco") == (
        "sql-comercial.database.windows.net",
        "sql-comercial",
        "banco",
    )
    assert azure.nomes_do_alvo("") == ()


def test_ca464_movimento_de_leitura_vem_do_alvo_e_de_escrita_vai_para_ele():
    leitura, escrita = (azure.ler_ligacoes("az_dados_movimentos", x)[0] for x in linhas(MOVIMENTOS))
    assert leitura.origem.recursos[-1] == "sql-comercial"
    assert leitura.destino.recursos == ("adf-dados",)
    assert escrita.origem.recursos == ("adf-dados",)
    assert "stsap" in escrita.destino.recursos


def test_ca464_app_insights_vai_da_origem_ao_alvo_com_chamadas_e_falhas():
    lig = azure.ler_ligacoes("az_appinsights_dependencias_30d", linhas(APPINSIGHTS)[0])[0]
    assert lig.origem.recursos == ("app-comercial", "appi-comercial")
    assert lig.destino.recursos == ("vm-sap-01",)
    assert (lig.chamadas, lig.falhas) == (1234, 5)


def test_ca464_mensageria_liga_o_namespace_a_cada_consumidor_nomeado():
    ligs = azure.ler_ligacoes("az_mensageria", linhas(MENSAGERIA)[0])
    assert [lig.destino.recursos for lig in ligs] == [("sap",), ("portal-x",)]
    assert ligs[0].origem.chaves() == (("azure_grupo_de_recursos", "rg-comercial-prd"),)
    assert ligs[0].destino.chaves() == (("azure_tag_aplicacao", "SAP"),)


def test_ca464_logic_app_que_escreve_envia_para_o_alvo():
    (lig,) = azure.ler_ligacoes("az_logicapps_conectores", linhas(LOGICAPPS)[0])
    assert lig.origem.recursos == ("la-integra",)
    assert lig.destino.recursos[-1] == "app-comercial"


def test_ca464_linha_sem_uma_das_pontas_e_recusada():
    campos = {**linhas(APPINSIGHTS)[0], "alvo": ""}
    with pytest.raises(RegraViolada):
        azure.ler_ligacoes("az_appinsights_dependencias_30d", campos)


def test_ca464_so_as_duas_pontas_casadas_e_diferentes_viram_sugestao_uma_por_par():
    coleta = ColetaAzureEntra()
    lig = azure.ler_ligacoes("az_appinsights_dependencias_30d", linhas(APPINSIGHTS)[0])[0]
    coleta.ligacao("a1", "a2", lig)
    coleta.ligacao("a1", "a2", lig)
    (mov,) = azure.ler_ligacoes("az_dados_movimentos", linhas(MOVIMENTOS)[1])
    coleta.ligacao("a1", "a2", mov)
    coleta.ligacao("a1", None, lig)
    coleta.ligacao("a1", "a1", mov)
    assert coleta.ligacoes_sugeridas() == 1
    assert coleta.contagens == {"ligacoes_sem_as_duas_pontas": 1, "ligacoes_no_mesmo_ativo": 1}
    assert coleta.ativos["a1"].envia_para["a2"].evidencia() == (
        "App Insights: 2.468 chamadas, 10 falhas em 30 dias; Data Factory: 1 atividade"
    )


def test_ca464_evidencia_cabe_no_limite_e_nao_tem_nome_nem_endereco():
    coleta = ColetaAzureEntra()
    for arquivo, conteudo in (
        ("az_appinsights_dependencias_30d", APPINSIGHTS),
        ("az_dados_movimentos", MOVIMENTOS),
        ("az_logicapps_conectores", LOGICAPPS),
        ("az_mensageria", MENSAGERIA),
    ):
        for x in linhas(conteudo):
            for lig in azure.ler_ligacoes(arquivo, x):
                coleta.ligacao("a1", "a2", lig)
    texto = coleta.ativos["a1"].envia_para["a2"].evidencia()
    assert len(texto) <= 200
    assert texto.startswith("App Insights") and "Mensageria: 2 consumidores" in texto
    assert not any(p in texto for p in ("sap", "comercial", "http", "10."))


# -- Entra ID (CA-465, CA-466) ---------------------------------------------------------------


def test_ca465_principal_so_le_app_id_nome_e_se_e_da_microsoft():
    portal, teams = (entra.ler_principal(x) for x in linhas(PRINCIPAIS))
    assert (portal.app_id, portal.nome, portal.da_microsoft) == (GUID_A, "Portal  Comercial", False)
    assert portal.nome_de_sistema() == ("Portal  Comercial", ("entra_app_id", GUID_A))
    assert teams.da_microsoft and teams.nome_de_sistema() is None


def test_ca465_logins_pelo_nome_e_ultimo_login_pelo_app_id():
    portal, _ = (entra.ler_logins(x) for x in linhas(SIGNINS))
    assert (portal.nome_do_app, portal.sucesso, portal.falha, portal.periodo_dias) == (
        "portal comercial",
        1234,
        12,
        30,
    )
    a, b = (entra.ler_ultima_atividade(x) for x in linhas(ULTIMA))
    assert (a.app_id, a.ultimo_login) == (GUID_A, date(2026, 12, 8))
    assert b.ultimo_login is None


@pytest.mark.parametrize(
    ("campos", "coluna"),
    [
        ({"appId": "nao-e-guid", "ultimoSignIn": ""}, "appId"),
        ({"appId": GUID_A, "ultimoSignIn": "ontem"}, "ultimoSignIn"),
    ],
)
def test_ca465_linha_fora_do_formato_e_recusada_citando_a_coluna(campos, coluna):
    with pytest.raises(RegraViolada, match=coluna):
        entra.ler_ultima_atividade(campos)


def test_ca465_login_de_dois_apps_do_mesmo_ativo_soma_e_fica_com_o_mais_recente():
    coleta = ColetaAzureEntra()
    coleta.logins("a1", entra.LoginsLidos("x", 10, 1, 30))
    coleta.logins("a1", entra.LoginsLidos("y", 5, 2, 30))
    coleta.ultima_atividade("a1", entra.UltimaAtividadeLida(GUID_A, date(2026, 12, 1)))
    coleta.ultima_atividade("a1", entra.UltimaAtividadeLida(GUID_B, date(2026, 12, 8)))
    coleta.ultima_atividade("a1", entra.UltimaAtividadeLida(GUID_B, None))
    login = coleta.ativos["a1"].login
    assert (login.sucesso, login.falha, login.ultimo_login, login.periodo_dias) == (
        15,
        3,
        date(2026, 12, 8),
        30,
    )


@pytest.mark.parametrize(
    ("login", "esperado"),
    [
        (LoginDaColeta(sucesso=3, falha=0), True),
        (LoginDaColeta(sucesso=0, falha=4), None),
        (LoginDaColeta(ultimo_login=date(2026, 9, 10)), True),
        (LoginDaColeta(ultimo_login=date(2026, 9, 9)), False),
        (LoginDaColeta(sucesso=2, ultimo_login=date(2025, 1, 1)), True),
        (LoginDaColeta(sucesso=0, ultimo_login=date(2025, 1, 1)), False),
        (LoginDaColeta(), None),
    ],
)
def test_ca466_uso_do_entra_so_diz_nao_pelo_ultimo_login(login, esperado):
    assert login.com_atividade_90d(COLETA) is esperado


def test_ca466_azure_so_diz_sim_pelas_chamadas_nas_duas_pontas():
    coleta = ColetaAzureEntra()
    lig = azure.ler_ligacoes("az_appinsights_dependencias_30d", linhas(APPINSIGHTS)[0])[0]
    coleta.ligacao("a1", None, lig)
    coleta.ligacao("a2", "a3", lig)
    coleta.recurso("a4", azure.ler_recurso("az_recursos_todos", linhas(RECURSOS)[0]))
    assert coleta.ativos["a1"].uso("azure", COLETA).com_atividade_90d is True
    assert coleta.ativos["a3"].uso("azure", COLETA).acessos == 1234
    assert coleta.ativos["a4"].uso("azure", COLETA) is None
    assert coleta.ativos["a4"].uso("entra", COLETA) is None


# -- índice e área de resultado --------------------------------------------------------------


def test_indice_so_casa_nome_de_um_ativo_so():
    indice = IndiceDaColeta()
    indice.guardar_recurso("App-Comercial", "a1")
    indice.guardar_recurso("kv", "a1")
    indice.guardar_recurso("kv", "a2")
    indice.guardar_app("portal comercial", "a1")
    assert indice.ativo_do_recurso(("nada", "app-comercial")) == (Achado.UM, "a1")
    assert indice.ativo_do_recurso(("kv",)) == (Achado.VARIOS, None)
    assert indice.ativo_do_recurso(()) == (Achado.NENHUM, None)
    assert indice.ativo_do_app("portal comercial") == (Achado.UM, "a1")
    assert IndiceDaColeta.de_dict(json.loads(json.dumps(indice.como_dict()))) == indice


def test_ca463_ca465_a_coleta_vai_e_volta_em_json_sem_nenhum_dado_proibido():
    coleta = ColetaAzureEntra()
    for x in linhas(RECURSOS):
        coleta.recurso("a1", azure.ler_recurso("az_recursos_todos", x))
    coleta.recurso("a2", azure.ler_recurso("az_vms", linhas(VMS)[0]))
    coleta.recurso("a1", azure.ler_recurso("az_web_apps", linhas(WEB_APPS)[0]))
    for x in linhas(APPINSIGHTS):
        for lig in azure.ler_ligacoes("az_appinsights_dependencias_30d", x):
            coleta.ligacao("a1", "a2", lig)
    coleta.logins("a1", entra.ler_logins(linhas(SIGNINS)[0]))
    coleta.ultima_atividade("a1", entra.ler_ultima_atividade(linhas(ULTIMA)[0]))
    texto = json.dumps(coleta.como_dict())
    assert not [p for p in PROIBIDOS if p.lower() in texto.lower()]
    volta = ColetaAzureEntra.de_dict(json.loads(texto))
    assert volta.como_dict() == coleta.como_dict()
    parcial = ColetaAzureEntra.de_dict(json.loads(texto))
    volta.juntar(parcial)
    assert len(volta.ativos["a1"].recursos) == 3
    assert volta.ativos["a1"].login.sucesso == 2468
    assert volta.ativos["a1"].envia_para["a2"].chamadas() == 2 * (1234 + 7)
