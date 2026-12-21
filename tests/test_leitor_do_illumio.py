"""Etapa 4 das varreduras brutas: o leitor do TrafficData do Illumio, sem banco.

CA-467 (ligação com porta, protocolo, fluxos, volume e período; nada de IP, host ou usuário) e
CA-469 (uso em 90 dias). Linhas sintéticas, com dado pessoal em todo campo que não se lê.
"""

from datetime import date
from functools import reduce

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_da_evidencia
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    achado_aceito,
    somar_dados,
)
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
    "srv-erp-01",
    "srv-bi-02",
    "maria.silva",
    "joao.souza",
    "sqlservr",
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
            "Destination Name": "srv-bi-02",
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
            "Connection State": "A",
            "Reported by": "srv-erp-01",
            "First Detected": "2026-10-01T08:00:00.000Z",
            "Last Detected": "2026-12-09T22:15:00.000Z",
            "Bytes In": "1000",
            "Bytes Out": "2000",
        }
    )
    base.update(campos)
    return base


LEITOR = il.LeitorDoIllumio()


def _achados(linha, grupo=None):
    return [x for x in LEITOR.ler(linha) if isinstance(x, Achado) and grupo in (None, x.grupo)]


def _contagens(linha):
    return [x.nome for x in LEITOR.ler(linha) if isinstance(x, Contagem)]


def _somado(*linhas, grupo=il.GRUPO_LIGACAO):
    """O que a área do resultado guarda: os dados das linhas somados como na 1A."""
    dados = [a.dados for x in linhas for a in _achados(x, grupo)]
    return il.Trafego.dos_dados(reduce(somar_dados, dados, {}))


# -- linha -----------------------------------------------------------------------------------


def test_ca467_a_linha_so_leva_as_colunas_usadas():
    f = il.ler_linha(_linha())
    assert (f.origem, f.destino) == ("APP-ERP", "APP-BI")
    assert (f.porta, f.protocolo, f.fluxos, f.volume) == (443, "TCP", 10, 3000)
    assert (f.primeira, f.ultima) == (date(2026, 10, 1), date(2026, 12, 9))
    texto = repr(f)
    for pessoal in PESSOAIS:
        assert pessoal not in texto


def test_ca467_nenhum_achado_leva_ip_host_ou_usuario():
    for achado in LEITOR.ler(_linha()):
        assert isinstance(achado, Achado)
        assert achado_aceito(achado)
        texto = repr(achado)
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
    ],
)
def test_datas_do_illumio(bruto, esperado):
    assert il.ler_linha(_linha(**{"Last Detected": bruto})).ultima == esperado


@pytest.mark.parametrize(
    ("coluna", "bruto"),
    [("Last Detected", "ontem"), ("First Detected", "13/45/2026")],
)
def test_data_nao_reconhecida_conta_e_deixa_a_linha_sem_periodo(coluna, bruto):
    linha = _linha(**{coluna: bruto})
    f = il.ler_linha(linha)
    assert not f.data_reconhecida
    # A primeira detecção sozinha não decide o uso: a linha fica sem período.
    assert (f.primeira, f.ultima) == (None, None)
    assert il.DATA_NAO_RECONHECIDA in _contagens(linha)
    assert "ultima" not in _achados(linha, il.GRUPO_USO)[0].dados


def test_sem_data_nenhuma_nao_e_data_nao_reconhecida():
    linha = _linha(**{"First Detected": "", "Last Detected": ""})
    f = il.ler_linha(linha)
    assert (f.primeira, f.ultima, f.data_reconhecida) == (None, None, True)
    assert _contagens(linha) == []


@pytest.mark.parametrize(
    ("bruto", "esperado"), [("6", "TCP"), ("17", "UDP"), ("1", "ICMP"), ("tcp", "TCP"), ("", None)]
)
def test_protocolo_pelo_nome(bruto, esperado):
    assert il.ler_linha(_linha(Protocol=bruto)).protocolo == esperado


def test_porta_fora_da_faixa_fica_sem_porta():
    assert il.ler_linha(_linha(Port="70000")).porta is None
    assert il.ler_linha(_linha(Port="")).porta is None


def test_volume_sem_numero_conta_zero():
    assert il.ler_linha(_linha(**{"Bytes In": "", "Bytes Out": "x"})).volume == 0
    assert il.ler_linha(_linha(**{"Bytes In": "1,500", "Bytes Out": "0"})).volume == 1500
    # Ponto de milhar é ambíguo (mil ou um): não se adivinha.
    assert il.ler_linha(_linha(**{"Bytes In": "12.000.000", "Bytes Out": "0"})).volume == 0


@pytest.mark.parametrize(
    "campos",
    [
        {"Num Flows": "muitos"},
        {"Num Flows": "-3"},
        {"Num Flows": "1.234"},
        {"Num Flows": "2.5"},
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
    assert list(LEITOR.ler(_linha(**campos))) == [REJEITADA]


# -- achados ---------------------------------------------------------------------------------


def test_ca467_par_de_aplicacoes_vira_ligacao_e_uso_nas_duas_pontas():
    achados = _achados(_linha())
    ligacao = [a for a in achados if a.grupo == il.GRUPO_LIGACAO]
    assert len(ligacao) == 1
    a = ligacao[0]
    assert a.chave == "dados"
    assert a.ponta.identificadores[0].tipo == "illumio_rotulo_app"
    assert (a.ponta.identificadores[0].valor, a.outra_ponta.identificadores[0].valor) == (
        "APP-ERP",
        "APP-BI",
    )
    assert (a.ponta.nome, a.outra_ponta.nome) == ("APP-ERP", "APP-BI")
    usos = sorted(a.ponta.nome for a in achados if a.grupo == il.GRUPO_USO)
    assert usos == ["APP-BI", "APP-ERP"]


def test_ponta_sem_aplicacao_e_mesma_aplicacao_nao_viram_ligacao():
    sem = _linha(**{"Destination Application": ""})
    assert [a.grupo for a in _achados(sem)] == [il.GRUPO_USO]
    assert _contagens(sem) == [il.PONTA_SEM_APLICACAO]
    mesma = _linha(**{"Destination Application": "APP-ERP"})
    assert [a.grupo for a in _achados(mesma)] == [il.GRUPO_USO]
    assert _contagens(mesma) == [il.MESMA_APLICACAO]
    nenhuma = _linha(**{"Source Application": " ", "Destination Application": ""})
    assert _achados(nenhuma) == []
    assert _contagens(nenhuma) == [il.PONTA_SEM_APLICACAO]


def test_ca467_a_area_soma_o_par_com_portas_e_periodo():
    t = _somado(
        _linha(),
        _linha(Port="1433", **{"Num Flows": "5", "First Detected": "2026-09-15"}),
        _linha(**{"Num Flows": "2", "Last Detected": "2026-12-10T01:00:00Z"}),
    )
    assert t.fluxos == 17
    assert t.volume == 9000
    assert (t.primeira, t.ultima) == (date(2026, 9, 15), date(2026, 12, 10))
    assert t.portas == {"443/TCP": 12, "1433/TCP": 5}


def test_ca469_a_area_soma_o_uso_da_aplicacao():
    t = _somado(
        _linha(),
        _linha(**{"Source Application": "APP-BI", "Destination Application": "APP-ERP"}),
        _linha(**{"Num Flows": "2", "Last Detected": "2026-12-10"}),
        grupo=il.GRUPO_USO,
    )
    # Duas pontas por linha, somadas pela aplicação na área; aqui, as duas juntas.
    assert t.fluxos == 2 * (10 + 10 + 2)
    assert t.ultima == date(2026, 12, 10)


# -- evidência -------------------------------------------------------------------------------


def test_ca467_evidencia_com_porta_protocolo_fluxos_volume_e_periodo():
    t = _somado(
        _linha(**{"Num Flows": "1234", "Bytes In": "12000000", "Bytes Out": "900000"}),
        _linha(Port="1433", **{"Num Flows": "3"}),
    )
    texto = il.evidencia(t)
    assert texto == "443/TCP, 1433/TCP; 1.237 fluxos; 12,3 MB; 01/10/2026 a 09/12/2026"
    assert motivo_da_evidencia(texto) is None


def test_evidencia_com_muitas_portas_resume_e_cabe():
    linhas = [_linha(Port=str(p), **{"Num Flows": str(100 - p)}) for p in range(1, 60)]
    texto = il.evidencia(_somado(*linhas))
    assert texto.startswith("1/TCP, 2/TCP, 3/TCP e mais 56 portas; ")
    assert len(texto) <= 200
    assert motivo_da_evidencia(texto) is None


def test_evidencia_com_numero_grande_nao_parece_ip():
    # 1.100.200.250 fluxos com ponto de milhar seria lido como IP e a evidência, recusada.
    t = _somado(_linha(**{"Num Flows": "1100200250", "Bytes In": "0", "Bytes Out": "0"}))
    texto = il.evidencia(t)
    assert "1.100,2 mi fluxos" in texto
    assert motivo_da_evidencia(texto) is None


def test_evidencia_sem_porta_nem_data():
    t = _somado(
        _linha(Port="", Protocol="", **{"First Detected": "", "Last Detected": "", "Bytes In": ""})
    )
    assert il.evidencia(t) == "10 fluxos; 2,0 KB"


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
