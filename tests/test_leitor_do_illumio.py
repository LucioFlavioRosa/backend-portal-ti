"""Etapa 4 das varreduras brutas: o leitor do TrafficData do Illumio, sem banco.

CA-467 (ligação com porta, protocolo, fluxos, volume e período; nada de IP, host ou usuário) e
CA-469 (uso em 90 dias). Linhas sintéticas, com dado pessoal em todo campo que não se lê.
"""

from collections import Counter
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


HOJE = date(2026, 12, 20)
LEITOR = il.LeitorDoIllumio(hoje=lambda: HOJE)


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
        ("12/9/2026 10:15 am", date(2026, 12, 9)),
        ("12/09/2026 lixo", None),
    ],
)
def test_datas_do_illumio(bruto, esperado):
    linha = _linha(**{"First Detected": "", "Last Detected": bruto})
    assert il.ler_linha(linha).ultima == esperado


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


def test_so_a_primeira_deteccao_prova_o_sim_mas_nao_o_nao():
    # A primeira sozinha não diz até quando houve tráfego: não se presume a última.
    linha = _linha(**{"Last Detected": ""})
    f = il.ler_linha(linha)
    assert (f.primeira, f.ultima, f.data_reconhecida) == (date(2026, 10, 1), None, True)
    dados = _achados(linha, il.GRUPO_USO)[0].dados
    assert (dados["ultima"], dados["sem_ultima"]) == ("2026-10-01", 1)
    assert il.atividade_do_uso(dados, COLETA) is True
    velha = _achados(_linha(**{"First Detected": "2026-06-01", "Last Detected": ""}), il.GRUPO_USO)
    assert il.atividade_do_uso(velha[0].dados, COLETA) is None


@pytest.mark.parametrize(
    ("linhas", "esperado"),
    [
        ([{}], True),
        ([{"Last Detected": "2026-09-10", "First Detected": "2026-09-01"}], False),
        # Uma linha antiga completa e uma recente só com a primeira: houve tráfego recente.
        (
            [
                {"Last Detected": "2026-09-10", "First Detected": "2026-09-01"},
                {"Last Detected": "", "First Detected": "2026-12-01"},
            ],
            True,
        ),
        # Antiga completa e antiga só com a primeira: o "não" não se prova.
        (
            [
                {"Last Detected": "2026-09-10", "First Detected": "2026-09-01"},
                {"Last Detected": "", "First Detected": "2026-08-01"},
            ],
            None,
        ),
        ([{"Last Detected": "", "First Detected": ""}], None),
        # Uma detecção depois da coleta não esconde a outra, válida, do mesmo ativo.
        (
            [
                {"Last Detected": "2026-12-09", "First Detected": "2026-12-01"},
                {"Last Detected": "2026-12-15", "First Detected": "2026-12-11"},
            ],
            True,
        ),
    ],
)
def test_ca469_atividade_pelo_que_a_area_somou(linhas, esperado):
    dados = [a.dados for x in linhas for a in _achados(_linha(**x), il.GRUPO_USO)[:1]]
    assert il.atividade_do_uso(reduce(somar_dados, dados, {}), COLETA) is esperado


def test_aplicacao_igual_ao_nome_da_maquina_nao_e_aplicacao():
    f = il.ler_linha(_linha(**{"Source Application": "SRV-ERP-01"}))
    assert f.origem is None
    f = il.ler_linha(_linha(**{"Destination Application": "srv-bi-02"}))
    assert f.destino is None


@pytest.mark.parametrize(
    ("primeira", "ultima", "reconhecida"),
    [
        ("2026-12-01", "2099-12-15", False),
        ("2099-01-01", "", False),
        # Um dia de folga para o fuso: a exportação em UTC pode estar um dia à frente.
        ("2026-12-01", "2026-12-21", True),
        ("2026-12-01", "2026-12-22", False),
    ],
)
def test_deteccao_depois_de_hoje_nao_e_reconhecida(primeira, ultima, reconhecida):
    linha = _linha(**{"First Detected": primeira, "Last Detected": ultima})
    f = il.ler_linha(linha, HOJE)
    assert f.data_reconhecida is reconhecida
    if not reconhecida:
        assert (f.primeira, f.ultima) == (None, None)
        assert il.DATA_NAO_RECONHECIDA in _contagens(linha)
        dados = _achados(linha, il.GRUPO_USO)[0].dados
        assert il.atividade_do_uso(dados, COLETA) is None


def test_periodo_invertido_e_data_nao_reconhecida():
    linha = _linha(**{"First Detected": "2026-12-09", "Last Detected": "2026-10-01"})
    f = il.ler_linha(linha)
    assert (f.primeira, f.ultima, f.data_reconhecida) == (None, None, False)


def test_sem_data_nenhuma_nao_e_data_nao_reconhecida():
    linha = _linha(**{"First Detected": "", "Last Detected": ""})
    f = il.ler_linha(linha)
    assert (f.primeira, f.ultima, f.data_reconhecida) == (None, None, True)
    assert _contagens(linha) == []


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("6", "TCP"),
        ("17", "UDP"),
        ("1", "ICMP"),
        ("tcp", "TCP"),
        ("", None),
        # Texto livre fora da lista nunca passa: poderia ser um nome de máquina.
        ("SRV-ERP-01", None),
        ("99", None),
    ],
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
        {"Source Application": "srv-erp-01.aegea.local"},
        {"Destination Application": "AEGEA\\joao.souza"},
        {"Num Flows": "9" * 19},
        {"Num Flows": "9" * 5000},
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


def test_porta_de_servico_pelo_numero_e_as_outras_por_faixa():
    t = _somado(
        _linha(Port="1433"),
        _linha(Port="4444"),
        _linha(Port="51515", Protocol="UDP"),
        _linha(Port="7"),
    )
    assert t.portas == {
        "1433/TCP": 10,
        "1024-49151/TCP": 10,
        "49152-65535/UDP": 10,
        "0-1023/TCP": 10,
    }


def test_varredura_de_portas_tem_poucas_chaves_e_a_evidencia_cabe():
    linhas = [_linha(Port=str(p), **{"Num Flows": "1"}) for p in range(1, 65536, 13)]
    t = _somado(*linhas)
    assert len(t.portas) <= len(il.PORTAS_DE_SERVICO) + 3
    texto = il.evidencia(t)
    assert texto.startswith("1024-49151/TCP, 49152-65535/TCP, 0-1023/TCP e mais ")
    assert len(texto) <= 200
    assert motivo_da_evidencia(texto) is None


def test_evidencia_no_pior_caso_cabe_e_nao_parece_ip():
    maior = "9" * 18
    t = il.Trafego(
        fluxos=int(maior),
        volume=int(maior),
        primeira=date(2026, 1, 1),
        ultima=date(2026, 12, 31),
        portas=Counter({f"{p}/ICMPV6": 1 for p in ("0-1023", "1024-49151", "49152-65535")}),
    )
    texto = il.evidencia(t)
    assert len(texto) <= 200
    assert motivo_da_evidencia(texto) is None


def test_evidencia_com_numero_grande_nao_parece_ip():
    # 1.100.200.250 fluxos com ponto de milhar seria lido como IP e a evidência, recusada.
    t = _somado(_linha(**{"Num Flows": "1100200250", "Bytes In": "0", "Bytes Out": "0"}))
    texto = il.evidencia(t)
    assert "1,1 bi fluxos" in texto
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
        (date(2026, 12, 10), True),  # o dia da coleta conta
        (date(2026, 12, 15), True),  # depois da coleta: a exportação é mais nova que a data
    ],
)
def test_ca469_atividade_em_90_dias_pela_ultima_deteccao(ultima, esperado):
    assert il.com_atividade_90d(ultima, COLETA) is esperado
