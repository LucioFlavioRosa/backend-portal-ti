"""Etapa 4 das varreduras brutas: o leitor do TrafficData do Illumio, sem banco.

CA-467 (ligação com porta, protocolo, fluxos, volume e período; nada de IP, host ou usuário),
CA-468 (o salvo pelo Excel é recusado) e CA-469 (uso em 90 dias). Arquivos sintéticos.
"""

import csv
import io
from datetime import date

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_da_evidencia
from app.dominio.leitores import illumio as il

CABECALHO = (
    "Source IP,Source IPList,Source Name,Source Hostname,Source Managed,Source Enforcement Mode,"
    "Source Application,Source Environment,Source Location,Source OS,Source Role,Source CSP ID,"
    "Source Account ID,Source Account Name,Source Tenant ID,Source Detail Type,Source Object Type,"
    "Source Category,Source Sub Category,Source Region,Source Process,Source Service,"
    "Source Username,Destination IP,Destination IPList,Destination Name,Destination Hostname,"
    "Destination Managed,Destination Enforcement Mode,Destination Application,"
    "Destination Environment,Destination Location,Destination OS,Destination Role,"
    "Destination FQDN,Transmission,Destination CSP ID,Destination Account ID,"
    "Destination Account Name,Destination Tenant ID,Destination Detail Type,"
    "Destination Object Type,Destination Category,Destination Sub Category,Destination Region,"
    "Port,Protocol,Destination Process,Destination Service,Destination Username,Num Flows,"
    "Connection State,Reported Policy,Reported by,First Detected,Last Detected,Network,"
    "Bytes In,Bytes Out"
)
COLUNAS = CABECALHO.split(",")
COLETA = date(2026, 12, 10)

#: O que nunca pode sair do leitor: IP, host, nome, usuário, processo, FQDN.
PESSOAIS = (
    "10.20.30.40",
    "172.16.0.9",
    "srv-erp-01.aegea.local",
    "maria.silva@aegea.com.br",
    "AEGEA\\joao.souza",
    "sqlservr.exe",
    "erp.aegea.com.br",
)


def _linha(**campos) -> dict[str, str]:
    """Uma linha do TrafficData com dado pessoal em todo campo que não se lê."""
    base = {c: "" for c in COLUNAS}
    base.update(
        {
            "Source IP": "10.20.30.40",
            "Source Name": "srv-erp-01",
            "Source Hostname": "srv-erp-01.aegea.local",
            "Source Username": "maria.silva@aegea.com.br",
            "Source Process": "sqlservr.exe",
            "Destination IP": "172.16.0.9",
            "Destination Hostname": "srv-bi-02.aegea.local",
            "Destination Username": "AEGEA\\joao.souza",
            "Destination FQDN": "erp.aegea.com.br",
            "Source Application": "APP-ERP",
            "Destination Application": "APP-BI",
            "Source Environment": "PRD",
            "Destination Environment": "PRD",
            "Port": "443",
            "Protocol": "TCP",
            "Num Flows": "10",
            "First Detected": "2026-10-01T08:00:00.000Z",
            "Last Detected": "2026-12-09T22:15:00.000Z",
            "Bytes In": "1000",
            "Bytes Out": "2000",
        }
    )
    base.update(campos)
    return base


# -- cabeçalho -------------------------------------------------------------------------------


def test_reconhece_o_trafficdata_pelo_cabecalho():
    assert il.reconhece(COLUNAS)
    assert il.conferir_cabecalho(CABECALHO) == COLUNAS
    assert il.conferir_cabecalho("﻿" + CABECALHO) == COLUNAS


def test_nao_reconhece_outro_csv():
    assert not il.reconhece(["ativo", "alvo", "valor"])
    with pytest.raises(RegraViolada, match="TrafficData"):
        il.conferir_cabecalho("ativo,alvo,valor")


def test_ca468_o_salvo_pelo_excel_e_recusado_com_o_que_fazer():
    # Cada linha inteira entre aspas, com vírgulas sobrando no fim.
    excel = f'"{CABECALHO}"' + "," * 38
    assert not il.reconhece(next(csv.reader(io.StringIO(excel))))
    with pytest.raises(RegraViolada) as erro:
        il.conferir_cabecalho(excel)
    assert "Excel" in str(erro.value)
    assert "Exporte de novo pelo Illumio" in str(erro.value)


# -- linha -----------------------------------------------------------------------------------


def test_ca467_a_linha_so_leva_as_colunas_usadas():
    f = il.ler_linha(_linha())
    assert (f.origem, f.destino) == ("APP-ERP", "APP-BI")
    assert (f.porta, f.protocolo, f.fluxos, f.bytes) == (443, "TCP", 10, 3000)
    assert (f.primeira, f.ultima) == (date(2026, 10, 1), date(2026, 12, 9))
    texto = repr(f)
    for pessoal in PESSOAIS:
        assert pessoal not in texto


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("2026-12-09T22:15:00.000Z", date(2026, 12, 9)),
        ("2026-12-09T22:15:00Z", date(2026, 12, 9)),
        ("2026-12-09 22:15:00", date(2026, 12, 9)),
        ("2026-12-09", date(2026, 12, 9)),
        ("12/9/2026, 10:15:00 PM", date(2026, 12, 9)),
        ("12/09/2026 22:15:00", date(2026, 12, 9)),
        ("1/2/2026", date(2026, 1, 2)),
        ("", None),
        ("ontem", None),
        ("13/45/2026", None),
    ],
)
def test_datas_do_illumio(bruto, esperado):
    assert il.ler_linha(_linha(**{"Last Detected": bruto})).ultima == esperado


@pytest.mark.parametrize(
    ("bruto", "esperado"), [("6", "TCP"), ("17", "UDP"), ("1", "ICMP"), ("tcp", "TCP"), ("", None)]
)
def test_protocolo_pelo_nome(bruto, esperado):
    assert il.ler_linha(_linha(Protocol=bruto)).protocolo == esperado


def test_porta_fora_da_faixa_fica_sem_porta():
    assert il.ler_linha(_linha(Port="70000")).porta is None
    assert il.ler_linha(_linha(Port="")).porta is None


def test_volume_sem_numero_conta_zero():
    assert il.ler_linha(_linha(**{"Bytes In": "", "Bytes Out": "x"})).bytes == 0
    assert il.ler_linha(_linha(**{"Bytes In": "1,500", "Bytes Out": "0"})).bytes == 1500


def test_aplicacao_vazia_e_ponta_sem_aplicacao():
    f = il.ler_linha(_linha(**{"Source Application": "  ", "Destination Application": ""}))
    assert (f.origem, f.destino) == (None, None)


@pytest.mark.parametrize(
    "campos",
    [
        {"Num Flows": "muitos"},
        {"Num Flows": "-3"},
        {"Source Application": "APP de maria.silva@aegea.com.br"},
        {"Destination Application": "10.20.30.40"},
        {"Source Application": "A" * 256},
    ],
)
def test_linha_rejeitada_sem_devolver_o_valor(campos):
    with pytest.raises(RegraViolada) as erro:
        il.ler_linha(_linha(**campos))
    for valor in campos.values():
        assert valor not in str(erro.value)


# -- agregação -------------------------------------------------------------------------------


def _trafego(*linhas):
    t = il.Trafego()
    for x in linhas:
        t.somar(il.ler_linha(x))
    return t


def test_ca467_agrega_por_par_de_aplicacoes():
    t = _trafego(
        _linha(),
        _linha(Port="1433", **{"Num Flows": "5", "First Detected": "2026-09-15"}),
        _linha(**{"Num Flows": "2", "Last Detected": "2026-12-10T01:00:00Z"}),
        _linha(**{"Source Application": "APP-BI", "Destination Application": "APP-ERP"}),
    )
    par = t.pares[("APP-ERP", "APP-BI")]
    assert par.fluxos == 17
    assert par.bytes == 9000
    assert (par.primeira, par.ultima) == (date(2026, 9, 15), date(2026, 12, 10))
    assert par.portas.most_common(1) == [((443, "TCP"), 12)]
    assert ("APP-BI", "APP-ERP") in t.pares
    assert t.aplicacoes["APP-ERP"].fluxos == 27
    assert t.aplicacoes["APP-ERP"].ultima == date(2026, 12, 10)


def test_ponta_sem_aplicacao_e_mesma_aplicacao_nao_viram_par():
    t = _trafego(
        _linha(**{"Destination Application": ""}),
        _linha(**{"Destination Application": "APP-ERP"}),
    )
    assert t.pares == {}
    assert t.sem_aplicacao == 1
    assert t.mesma_aplicacao == 1
    # O uso vem das duas linhas: a ponta com aplicação teve tráfego.
    assert t.aplicacoes["APP-ERP"].fluxos == 20


def test_data_nao_reconhecida_e_contada():
    t = _trafego(_linha(**{"First Detected": "?", "Last Detected": "?"}))
    assert t.datas_nao_reconhecidas == 1
    par = t.pares[("APP-ERP", "APP-BI")]
    assert (par.primeira, par.ultima) == (None, None)


def test_estatisticas_de_rotulos_do_mesmo_par_de_ativos_se_juntam():
    t = _trafego(
        _linha(),
        _linha(**{"Source Application": "APP-ERP-2", "Port": "22", "Last Detected": "2026-12-01"}),
    )
    junto = il.EstatisticaDoPar()
    junto.juntar(t.pares[("APP-ERP", "APP-BI")])
    junto.juntar(t.pares[("APP-ERP-2", "APP-BI")])
    assert junto.fluxos == 20
    assert junto.ultima == date(2026, 12, 9)
    assert junto.portas[(22, "TCP")] == 10


# -- evidência -------------------------------------------------------------------------------


def test_ca467_evidencia_com_porta_protocolo_fluxos_volume_e_periodo():
    t = _trafego(
        _linha(**{"Num Flows": "1234", "Bytes In": "12000000", "Bytes Out": "900000"}),
        _linha(Port="1433", **{"Num Flows": "3"}),
    )
    texto = il.evidencia(t.pares[("APP-ERP", "APP-BI")])
    assert texto == "443/TCP, 1433/TCP; 1.237 fluxos; 12,3 MB; 01/10/2026 a 09/12/2026"
    assert motivo_da_evidencia(texto) is None


def test_evidencia_com_muitas_portas_resume_e_cabe():
    linhas = [_linha(Port=str(p), **{"Num Flows": str(100 - p)}) for p in range(1, 60)]
    texto = il.evidencia(_trafego(*linhas).pares[("APP-ERP", "APP-BI")])
    assert texto.startswith("1/TCP, 2/TCP, 3/TCP e mais 56 portas; ")
    assert len(texto) <= 200
    assert motivo_da_evidencia(texto) is None


def test_evidencia_com_numero_grande_nao_parece_ip():
    # 1.100.200.250 fluxos com ponto de milhar seria lido como IP e a evidência, recusada.
    t = _trafego(_linha(**{"Num Flows": "1100200250", "Bytes In": "0", "Bytes Out": "0"}))
    texto = il.evidencia(t.pares[("APP-ERP", "APP-BI")])
    assert "1.100,2 mi fluxos" in texto
    assert motivo_da_evidencia(texto) is None


def test_evidencia_sem_porta_nem_data():
    t = _trafego(
        _linha(Port="", Protocol="", **{"First Detected": "", "Last Detected": "", "Bytes In": ""})
    )
    assert il.evidencia(t.pares[("APP-ERP", "APP-BI")]) == "10 fluxos; 2,0 KB"


# -- uso -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ultima", "esperado"),
    [
        (date(2026, 12, 9), True),
        (date(2026, 9, 11), True),  # 90 dias antes da coleta: ainda conta
        (date(2026, 9, 10), False),
        (None, None),
    ],
)
def test_ca469_atividade_em_90_dias_pela_ultima_deteccao(ultima, esperado):
    assert il.com_atividade_90d(ultima, COLETA) is esperado


# -- data da coleta --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("nome", "esperado"),
    [
        ("TrafficData 12_10_2026, 4_39_08 PM.csv", date(2026, 12, 10)),
        ("Illumio - TrafficData 12_10_2026, 4_39_08 PM (1).csv", date(2026, 12, 10)),
        ("TrafficData 1_2_2026.csv", date(2026, 1, 2)),
        ("TrafficData.csv", None),
        ("TrafficData 13_40_2026.csv", None),
    ],
)
def test_data_da_coleta_pelo_nome_do_arquivo(nome, esperado):
    assert il.coletado_em_pelo_nome(nome) == esperado
