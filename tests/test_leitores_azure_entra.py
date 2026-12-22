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

from app.dominio.arquivo_bruto import reconhecer
from app.dominio.detalhes_da_varredura import contagens, texto_do_evento
from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    Identificador,
    Ponta,
    achado_aceito,
    somar_dados,
)
from app.dominio.leitores import azure, entra
from app.dominio.leitores.campos_da_linha import contagem, data
from app.dominio.leitores.indice_da_coleta import IndiceDaColeta, NoIndice, pendentes_distintos
from app.dominio.login import LoginDaColeta
from app.dominio.uso import MAIOR_CONTAGEM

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



def ler(tipo: str, conteudo: str) -> list:
    """Os achados e contagens que o leitor do tipo dá para todas as linhas do arquivo."""
    leitor = {**azure.LEITORES_DA_AZURE, **entra.LEITORES_DO_ENTRA}[tipo]
    return [item for x in linhas(conteudo) for item in leitor.ler(x)]


def achados(tipo: str, conteudo: str, grupo: str | None = None) -> list[Achado]:
    return [a for a in ler(tipo, conteudo) if isinstance(a, Achado) and grupo in (None, a.grupo)]


def somados(lista: list[Achado]) -> dict[str, int | str]:
    """Os dados somados como a área do resultado soma (números somam, texto: o maior)."""
    total: dict[str, int | str] = {}
    for a in lista:
        total = somar_dados(total, a.dados)
    return total


def gravavel(lista: list[Achado]) -> str:
    """O que a área do resultado guardaria: grupo, chave e dados (as pontas não são guardadas)."""
    return json.dumps([[a.grupo, a.chave, dict(a.dados)] for a in lista], ensure_ascii=False)


# -- reconhecimento (catálogo da 1A) e registro ---------------------------------------------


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
def test_o_arquivo_sintetico_e_reconhecido_e_tem_leitor(conteudo, tipo):
    r = reconhecer(f"{tipo}.csv", conteudo.split("\r\n", 1)[0])
    assert r.tipo is not None and r.tipo.tipo == tipo
    leitor = {**azure.LEITORES_DA_AZURE, **entra.LEITORES_DO_ENTRA}[tipo]
    assert leitor.tipo == tipo


def test_ligacoes_e_logins_por_nome_dependem_dos_arquivos_que_casam_o_nome():
    assert azure.LEITORES_DA_AZURE["az_mensageria"].depois_de == set(azure.ARQUIVOS_DE_RECURSO)
    assert entra.LEITORES_DO_ENTRA["entra_signins_por_aplicacao_30d"].depois_de == {
        "entra_service_principals"
    }
    sem_dependencia = [
        entra.LEITORES_DO_ENTRA["entra_sp_ultima_atividade"],
        entra.LEITORES_DO_ENTRA["entra_service_principals"],
        azure.LEITORES_DA_AZURE["az_vms"],
    ]
    assert not [x for x in sem_dependencia if getattr(x, "depois_de", None)]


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
    assert (kv.objeto, kv.ambiente, kv.detalhe) == (
        "recurso",
        "qas",
        "Região eastus2 · microsoft.keyvault/vaults",
    )


def test_ca463_o_leitor_de_recursos_da_um_achado_por_recurso_com_a_ponta_pela_tag():
    app, sql, _ = achados("az_recursos_todos", RECURSOS)
    assert (app.grupo, app.chave) == ("recurso_azure", "web_app|rg-comercial-prd|app-comercial")
    assert app.ponta == Ponta(
        (
            Identificador("azure_tag_aplicacao", "SCAE"),
            Identificador("azure_grupo_de_recursos", "rg-comercial-prd"),
        ),
        nome="SCAE",
    )
    assert app.outra_ponta is None
    assert sql.ponta.nome == "rg-comercial-prd"
    assert all(achado_aceito(a) for a in achados("az_recursos_todos", RECURSOS))


def test_ca463_arquivo_do_tipo_le_a_tag_do_json_sem_ler_o_dono_nem_o_computador():
    (vm,) = achados("az_vms", VMS)
    assert vm.dados == {
        "objeto": "vm",
        "nome": "vm-sap-01",
        "grupo": "rg-sap",
        "regiao": "brazilsouth",
        "ambiente": "prd",
    }
    assert vm.ponta.identificadores[0] == Identificador("azure_tag_aplicacao", "SAP")


@pytest.mark.parametrize(
    ("campo", "valor"),
    [("name", ""), ("name", "maria@aegea.com.br"), ("name", "srv 10.0.0.1"), ("resourceGroup", "")],
)
def test_ca463_recurso_sem_nome_ou_com_contato_e_rejeitado_sem_repetir_o_valor(campo, valor):
    campos = {**linhas(RECURSOS)[0], campo: valor}
    with pytest.raises(RegraViolada) as erro:
        azure.ler_recurso("az_recursos_todos", campos)
    assert not valor or valor not in str(erro.value)
    assert list(azure.LEITORES_DA_AZURE["az_recursos_todos"].ler(campos)) == [REJEITADA]


def test_ca463_tag_com_email_nao_vira_chave():
    campos = {**linhas(RECURSOS)[0], "tagAplicacao": "fulano@aegea.com.br"}
    r = azure.ler_recurso("az_recursos_todos", campos)
    assert r.tag_aplicacao is None
    assert r.chaves() == (("azure_grupo_de_recursos", "rg-comercial-prd"),)


def test_ca463_o_mesmo_recurso_em_dois_arquivos_tem_a_mesma_chave_e_os_dados_se_completam():
    (web,) = achados("az_web_apps", WEB_APPS)
    todos = achados("az_recursos_todos", RECURSOS)[0]
    assert web.chave == todos.chave
    r = azure.recurso_dos_dados(somados([web, todos]))
    assert (r.ambiente, r.tipo_arm) == ("prd", "microsoft.web/sites")
    assert r.tag_aplicacao is None  # a tag só serve para casar: não fica na área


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
    # Só o recurso casado na coleta acha a ponta: nem a tag nem o grupo de recursos.
    assert azure.ponta_da_ligacao(ligs[0].origem) == Ponta(
        (Identificador("recurso_da_coleta", "sb-comercial"),)
    )
    assert azure.ponta_da_ligacao(ligs[0].destino) == Ponta(
        (Identificador("recurso_da_coleta", "sap"),)
    )


def test_ca464_logic_app_que_escreve_envia_para_o_alvo():
    (lig,) = azure.ler_ligacoes("az_logicapps_conectores", linhas(LOGICAPPS)[0])
    assert lig.origem.recursos == ("la-integra",)
    assert lig.destino.recursos[-1] == "app-comercial"


def test_ca464_linha_sem_uma_das_pontas_e_rejeitada():
    campos = {**linhas(APPINSIGHTS)[0], "alvo": ""}
    with pytest.raises(RegraViolada):
        azure.ler_ligacoes("az_appinsights_dependencias_30d", campos)
    leitor = azure.LEITORES_DA_AZURE["az_appinsights_dependencias_30d"]
    assert list(leitor.ler(campos)) == [REJEITADA]


def test_ca464_a_ponta_da_ligacao_casa_pelo_recurso_da_coleta_e_nunca_por_nome_parecido():
    (lig, *_) = achados("az_appinsights_dependencias_30d", APPINSIGHTS, "ligacao_azure")
    assert (lig.chave, lig.ponta.nome, lig.outra_ponta.nome) == ("dados", None, None)
    assert lig.ponta.identificadores == (
        Identificador("recurso_da_coleta", "app-comercial"),
        Identificador("recurso_da_coleta", "appi-comercial"),
    )
    assert lig.outra_ponta.identificadores == (Identificador("recurso_da_coleta", "vm-sap-01"),)


def test_ca464_a_mesma_ligacao_de_varios_arquivos_soma_numa_evidencia_so():
    lista = [
        *achados("az_appinsights_dependencias_30d", APPINSIGHTS, "ligacao_azure"),
        *achados("az_appinsights_dependencias_30d", APPINSIGHTS, "ligacao_azure"),
        achados("az_dados_movimentos", MOVIMENTOS, "ligacao_azure")[1],
    ]
    assert {a.chave for a in lista} == {"dados"}
    assert azure.evidencia_da_ligacao(somados(lista)) == (
        "App Insights: 2.482 chamadas, 10 falhas em 30 dias; Data Factory: 1 atividade"
    )


def test_ca464_evidencia_cabe_no_limite_e_nao_tem_nome_nem_endereco():
    lista = [
        a
        for tipo, conteudo in (
            ("az_appinsights_dependencias_30d", APPINSIGHTS),
            ("az_dados_movimentos", MOVIMENTOS),
            ("az_logicapps_conectores", LOGICAPPS),
            ("az_mensageria", MENSAGERIA),
        )
        for a in achados(tipo, conteudo, "ligacao_azure")
    ]
    texto = azure.evidencia_da_ligacao(somados(lista))
    assert len(texto) <= 200
    assert texto.startswith("App Insights") and "Mensageria: 2 consumidores" in texto
    assert not any(p in texto for p in ("sap", "comercial", "http", "10."))


# -- Entra ID (CA-465, CA-466) ---------------------------------------------------------------


def test_ca465_principal_so_le_app_id_nome_e_se_e_da_microsoft():
    portal, teams = (entra.ler_principal(x) for x in linhas(PRINCIPAIS))
    assert (portal.app_id, portal.nome, portal.da_microsoft) == (GUID_A, "Portal  Comercial", False)
    assert portal.nome_de_sistema() == ("Portal  Comercial", ("entra_app_id", GUID_A))
    assert teams.da_microsoft and teams.nome_de_sistema() is None


def test_ca465_o_aplicativo_casa_pelo_app_id_e_guarda_so_o_resumo_do_nome():
    portal, teams = achados("entra_service_principals", PRINCIPAIS)
    assert (portal.grupo, portal.dados) == ("app_entra", {})
    assert portal.chave == entra.chave_do_app("portal   COMERCIAL")
    assert "portal" not in portal.chave and len(portal.chave) == 32
    assert portal.ponta == Ponta((Identificador("entra_app_id", GUID_A),), nome="Portal  Comercial")
    assert teams.ponta.nome is None


def test_ca465_logins_pelo_nome_do_aplicativo_e_ultimo_login_pelo_app_id():
    portal, _ = achados("entra_signins_por_aplicacao_30d", SIGNINS)
    assert portal.grupo == "login_entra"
    assert portal.chave == "entra|" + entra.chave_do_app("Portal Comercial")
    assert portal.ponta == Ponta(
        (Identificador("app_da_coleta", entra.chave_do_app("Portal Comercial")),)
    )
    assert portal.dados == {"sucesso": 1234, "falha": 12, "periodo_dias": "030"}
    itens = ler("entra_sp_ultima_atividade", ULTIMA)
    assert itens[1] == Contagem("sem_data_de_login")
    assert itens[0].ponta == Ponta((Identificador("entra_app_id", GUID_A),))
    assert itens[0].dados == {"ultimo_login": "2026-12-08"}


@pytest.mark.parametrize(
    ("campos", "coluna"),
    [
        ({"appId": "nao-e-guid", "ultimoSignIn": ""}, "appId"),
        ({"appId": GUID_A, "ultimoSignIn": "ontem"}, "ultimoSignIn"),
    ],
)
def test_ca465_linha_fora_do_formato_e_rejeitada_citando_a_coluna(campos, coluna):
    with pytest.raises(RegraViolada, match=coluna):
        entra.ler_ultima_atividade(campos)
    assert list(entra.LEITORES_DO_ENTRA["entra_sp_ultima_atividade"].ler(campos)) == [REJEITADA]


def test_ca465_login_de_dois_apps_do_mesmo_ativo_soma_e_fica_com_o_mais_recente():
    lidos = [
        entra.dados_dos_logins(entra.LoginsLidos("x", 10, 1, 30)),
        entra.dados_dos_logins(entra.LoginsLidos("y", 5, 2, 7)),
        {"ultimo_login": "2026-12-01"},
        {"ultimo_login": "2026-12-08"},
    ]
    total: dict[str, int | str] = {}
    for dados in lidos:
        total = somar_dados(total, dados)
    login = entra.login_dos_dados(total)
    assert (login.sucesso, login.falha, login.ultimo_login, login.periodo_dias) == (
        15,
        3,
        date(2026, 12, 8),
        30,
    )


def test_ca465_so_o_ultimo_login_da_um_login_sem_contagens_e_o_periodo_padrao():
    login = entra.login_dos_dados({"ultimo_login": "2026-12-08"})
    assert (login.sucesso, login.falha, login.periodo_dias) == (None, None, 30)
    assert not login.vazio()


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
    uso = achados("az_appinsights_dependencias_30d", APPINSIGHTS, "uso_azure")
    assert [(a.chave, a.dados) for a in uso] == [
        ("chamou", {"chamadas": 1234}),
        ("foi_chamado", {"chamadas": 1234}),
        ("chamou", {"chamadas": 7}),
        ("foi_chamado", {"chamadas": 7}),
    ]
    assert not achados("az_dados_movimentos", MOVIMENTOS, "uso_azure")
    assert not achados("az_recursos_todos", RECURSOS, "uso_azure")


# -- índice da coleta e o que a área guarda ---------------------------------------------------


def test_indice_so_casa_nome_de_um_ativo_so():
    indice = IndiceDaColeta()
    indice.guardar_recurso("App-Comercial", "a1")
    indice.guardar_recurso("kv", "a1")
    indice.guardar_recurso("kv", "a2")
    indice.guardar_app("Portal  Comercial", "a1")
    assert indice.ativo_do_recurso("app-comercial") == (NoIndice.UM, "a1")
    assert indice.ativo_do_recurso("KV") == (NoIndice.VARIOS, None)
    assert indice.ativo_do_recurso("nada") == (NoIndice.NENHUM, None)
    assert indice.ativo_do_app("portal comercial") == (NoIndice.UM, "a1")


def test_p178_o_indice_guarda_os_identificadores_de_quem_so_casa_por_sugestao():
    indice = IndiceDaColeta()
    indice.guardar_pendente(app=False, nome="API-Destino", chaves=["tag:x", "grupo:rg"])
    indice.guardar_pendente(app=False, nome="api-destino", chaves=["grupo:rg"])
    indice.guardar_pendente(app=True, nome="api-destino", chaves=["app:g"])
    # O mesmo recurso em duas linhas é um só; aplicativo e recurso não se misturam.
    assert indice.pendentes(app=False, nome="api-destino") == [frozenset({"tag:x", "grupo:rg"})]
    indice.guardar_pendente(app=False, nome="api-destino", chaves=["grupo:outro"])
    assert len(indice.pendentes(app=False, nome="api-destino")) == 2
    assert indice.pendentes(app=True, nome="API-DESTINO") == [frozenset({"app:g"})]
    assert indice.pendentes(app=False, nome="nada") == []
    # O índice dos casados não vê os pendentes.
    assert indice.ativo_do_recurso("api-destino") == (NoIndice.NENHUM, None)


def test_p178_pendentes_que_se_tocam_sao_um_so_e_os_outros_sao_distintos():
    # O mesmo recurso em dois arquivos tem o grupo em comum: é um só.
    assert pendentes_distintos([frozenset({"tag:x", "grupo:rg"}), frozenset({"grupo:rg"})]) == [
        frozenset({"tag:x", "grupo:rg"})
    ]
    # Recursos de mesmo nome sem nada em comum são distintos; um terceiro pode juntá-los.
    a, b = frozenset({"grupo:a"}), frozenset({"grupo:b"})
    assert sorted(pendentes_distintos([a, b]), key=sorted) == [a, b]
    assert pendentes_distintos([a, b, frozenset({"grupo:a", "grupo:b"})]) == [a | b]
    assert pendentes_distintos([]) == []

def test_ca463_ca464_ca465_a_area_nao_recebe_nenhum_dado_proibido():
    lista = [
        a
        for tipo, conteudo in (
            ("az_recursos_todos", RECURSOS),
            ("az_vms", VMS),
            ("az_web_apps", WEB_APPS),
            ("az_dados_movimentos", MOVIMENTOS),
            ("az_appinsights_dependencias_30d", APPINSIGHTS),
            ("az_mensageria", MENSAGERIA),
            ("az_logicapps_conectores", LOGICAPPS),
            ("entra_service_principals", PRINCIPAIS),
            ("entra_signins_por_aplicacao_30d", SIGNINS),
            ("entra_sp_ultima_atividade", ULTIMA),
        )
        for a in achados(tipo, conteudo)
    ]
    texto = gravavel(lista)
    assert not [p for p in PROIBIDOS if p.lower() in texto.lower()]
    assert all(achado_aceito(a) for a in lista)


# -- rodada 1 do Codex: o que a leitura recusa ou deixa de fora ---------------------------------


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("1.000", 1000), ("12.000", 12000), ("1.234.000", 1234000), ("7.0", 7), ("15", 15)],
)
def test_contagem_com_milhar_terminado_em_zero_nao_perde_os_zeros(valor, esperado):
    assert contagem({"n": valor}, "n") == esperado


def test_contagem_com_algarismos_demais_e_recusada_sem_estourar():
    with pytest.raises(RegraViolada):
        contagem({"n": "9" * 5000}, "n")


@pytest.mark.parametrize("valor", ["2026-12-091", "09/12/2026abc", "2026-12-09 lixo"])
def test_data_com_sobra_e_recusada(valor):
    with pytest.raises(RegraViolada):
        data({"d": valor}, "d")


@pytest.mark.parametrize("valor", ["2026-12-09", "2026-12-09T10:11:12Z", "09/12/2026 10:11"])
def test_data_com_ou_sem_hora_e_aceita(valor):
    assert data({"d": valor}, "d") == date(2026, 12, 9)


@pytest.mark.parametrize(
    ("tipo", "objeto"),
    [
        ("Microsoft.Compute/virtualMachineScaleSets", "recurso"),
        ("Microsoft.Compute/virtualMachines/extensions", "recurso"),
        ("Microsoft.Sql/servers/firewallRules", "recurso"),
        ("Microsoft.Sql/servers/databases", "banco"),
        ("Microsoft.Compute/virtualMachines", "vm"),
    ],
)
def test_ca463_o_tipo_arm_completo_decide_o_objeto(tipo, objeto):
    assert azure.objeto_do_tipo(tipo) == objeto


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("name", "srv-app.interno.local"),
        ("resourceGroup", "10.1.2.3"),
        ("resourceGroup", "srv.interno.local"),
    ],
)
def test_ca463_nome_com_host_ou_grupo_com_ip_recusa_a_linha(campo, valor):
    campos = {**linhas(RECURSOS)[0], campo: valor}
    with pytest.raises(RegraViolada) as erro:
        azure.ler_recurso("az_recursos_todos", campos)
    assert valor not in str(erro.value)


def test_ca463_tipo_arm_que_nao_comeca_por_provedor_fica_de_fora():
    campos = {**linhas(RECURSOS)[0], "type": "10.1.2.3/recurso"}
    assert azure.ler_recurso("az_recursos_todos", campos).tipo_arm is None


def test_ca463_bancos_de_tipos_diferentes_nao_se_fundem():
    base = linhas(RECURSOS)[0]
    a, b = (
        azure.ler_recurso("az_recursos_todos", {**base, "type": t})
        for t in ("Microsoft.Sql/servers/databases", "Microsoft.DBforPostgreSQL/servers")
    )
    assert a.objeto == b.objeto == "banco"
    assert a.chave_da_area() != b.chave_da_area()


def test_ca463_regiao_e_tipo_fora_do_formato_ficam_de_fora():
    campos = {**linhas(RECURSOS)[0], "location": "C:/pasta x", "type": "qualquer coisa"}
    r = azure.ler_recurso("az_recursos_todos", campos)
    assert (r.regiao, r.tipo_arm, r.objeto) == (None, None, "recurso")


def test_ca463_tags_fundas_ou_com_controle_sao_tag_ausente():
    fundo = "[" * 100_000 + "]" * 100_000
    for tags in (fundo, '{"aplicacao": "SAP\\u0000"}'):
        campos = {**linhas(VMS)[0], "tags": tags}
        assert azure.ler_recurso("az_vms", campos).tag_aplicacao is None


@pytest.mark.parametrize(
    "alvo", ["10.1.2.3", "10.1.2.3:1433", "[2001:db8::1]:443", "2001:db8::1", "https://10.0.0.9/x"]
)
def test_ca464_endereco_ip_nao_vira_nome_de_recurso(alvo):
    assert azure.nomes_do_alvo(alvo) == ()


def test_ca464_alvo_com_nomes_demais_recusa_a_linha_em_vez_de_cortar():
    alvo = " | ".join(f"srv{i}" for i in range(500))
    with pytest.raises(RegraViolada):
        azure.nomes_do_alvo(alvo)


@pytest.mark.parametrize("sentido", ["execucao", "Execução", "run", "chama pipeline"])
def test_ca464_sentido_de_execucao_vai_para_o_alvo(sentido):
    campos = {**linhas(MOVIMENTOS)[0], "sentido": sentido}
    (lig,) = azure.ler_ligacoes("az_dados_movimentos", campos)
    assert lig.origem.recursos == ("adf-dados",)
    assert lig.destino.recursos[-1] == "sql-comercial"


def test_ca464_logic_app_com_sentido_chama_pipeline_envia_para_o_alvo():
    # A lista de sentidos é a mesma dos dois arquivos (REGRAS §15.10).
    campos = {**linhas(LOGICAPPS)[0], "sentido": "chama pipeline"}
    (lig,) = azure.ler_ligacoes("az_logicapps_conectores", campos)
    assert lig.origem.recursos == ("la-integra",)
    assert lig.destino.recursos[-1] == "app-comercial"


def test_ca464_app_insights_sem_falhas_nao_inventa_zero():
    campos = {**linhas(APPINSIGHTS)[0], "falhas": ""}
    (lig,) = azure.ler_ligacoes("az_appinsights_dependencias_30d", campos)
    dados = azure.dados_da_ligacao(lig)
    assert "falhas" not in dados
    assert azure.evidencia_da_ligacao(dados) == "App Insights: 1.234 chamadas em 30 dias"


def test_ca464_sentido_desconhecido_e_recusado():
    campos = {**linhas(MOVIMENTOS)[0], "sentido": "leitrua"}
    with pytest.raises(RegraViolada):
        azure.ler_ligacoes("az_dados_movimentos", campos)


def test_ca464_consumidores_na_mesma_grafia_sao_um_so():
    campos = {**linhas(MENSAGERIA)[0], "consumidores": "SAP|sap|Sap"}
    assert len(azure.ler_ligacoes("az_mensageria", campos)) == 1


def test_ca464_app_insights_sem_chamadas_e_recusado():
    campos = {**linhas(APPINSIGHTS)[0], "chamadas": ""}
    with pytest.raises(RegraViolada):
        azure.ler_ligacoes("az_appinsights_dependencias_30d", campos)


@pytest.mark.parametrize("valor", ["D999", "-30", "abc120", "0", "D180"])
def test_ca465_periodo_fora_do_formato_e_recusado(valor):
    with pytest.raises(RegraViolada):
        entra.periodo_em_dias(valor)


@pytest.mark.parametrize(("valor", "dias"), [("D30", 30), ("30 dias", 30), ("", 30), ("7d", 7)])
def test_ca465_periodo_aceito(valor, dias):
    assert entra.periodo_em_dias(valor) == dias


def test_ca465_logins_sem_as_duas_contagens_sao_recusados():
    campos = {**linhas(SIGNINS)[0], "signInsComSucesso": "", "signInsComFalha": ""}
    with pytest.raises(RegraViolada):
        entra.ler_logins(campos)


def test_ca465_contagem_ausente_nao_vira_zero():
    campos = {**linhas(SIGNINS)[0], "signInsComFalha": ""}
    assert entra.dados_dos_logins(entra.ler_logins(campos)) == {
        "sucesso": 1234,
        "periodo_dias": "030",
    }


def test_ca465_soma_acima_da_coluna_fica_no_teto():
    login = entra.login_dos_dados({"sucesso": 10**12, "periodo_dias": "030"})
    assert login.sucesso == MAIOR_CONTAGEM


def test_ca465_periodo_longo_com_sucesso_nao_prova_90_dias():
    login = LoginDaColeta(periodo_dias=180, sucesso=5, falha=0, ultimo_login=None)
    assert login.com_atividade_90d(date(2026, 12, 9)) is None


def test_ca465_ultimo_login_depois_da_coleta_nao_diz_nada():
    login = LoginDaColeta(periodo_dias=30, sucesso=0, falha=0, ultimo_login=date(2027, 1, 1))
    assert login.com_atividade_90d(date(2026, 12, 9)) is None


def test_ca463_recursos_sem_objeto_proprio_e_tipos_diferentes_nao_se_fundem():
    base = linhas(RECURSOS)[0]
    a = azure.ler_recurso("az_recursos_todos", {**base, "type": "Microsoft.Network/a/b"})
    b = azure.ler_recurso("az_recursos_todos", {**base, "type": "Microsoft.Insights/c/d"})
    assert a.objeto == b.objeto == "recurso"
    assert a.chave_da_area() != b.chave_da_area()


def test_ca465_aplicativos_do_ativo_se_juntam_sem_login_depois_da_coleta():
    login = entra.login_dos_aplicativos(
        [
            {"sucesso": 5, "periodo_dias": "030"},
            {"sucesso": 0, "falha": 2, "periodo_dias": "007"},
            {"ultimo_login": "2026-12-01"},
            {"ultimo_login": "2027-01-01"},
        ],
        COLETA,
    )
    assert login == LoginDaColeta(
        periodo_dias=30, sucesso=5, falha=2, ultimo_login=date(2026, 12, 1)
    )
    assert login.com_atividade_90d(COLETA) is True


def test_ca464_par_com_linha_sem_falhas_nao_mostra_total_de_falhas():
    com, sem = (
        azure.dados_da_ligacao(
            azure.ler_ligacoes(
                "az_appinsights_dependencias_30d", {**linhas(APPINSIGHTS)[0], "falhas": f}
            )[0]
        )
        for f in ("5", "")
    )
    assert azure.evidencia_da_ligacao(somar_dados(com, sem)) == (
        "App Insights: 2.468 chamadas em 30 dias"
    )


def test_ca465_duas_datas_do_mesmo_aplicativo_ficam_em_linhas_separadas():
    base = linhas(ULTIMA)[0]
    a, b = (
        entra.achados_da_ultima_atividade({**base, "ultimoSignIn": d})[0]
        for d in ("2026-12-01", "2027-01-01")
    )
    assert a.chave != b.chave
