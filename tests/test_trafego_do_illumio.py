"""TrafficData do Illumio de ponta a ponta (etapa 4, CA-467 a CA-469): enviar, aplicar, ficha.

Arquivo sintético com o cabeçalho do real (59 colunas, vírgula), enviado pela importação em
partes (1A) e casado pelo identificador `illumio_rotulo_app` (1B). IP, host, usuário, processo e
FQDN são inventados e estão em toda linha: provam que nada deles chega ao banco, ao resumo, ao
relatório ou ao histórico.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_ativos import (
    AtivoEvento,
    AtivoIdentificador,
    Dependencia,
    ImportacaoDaVarredura,
    UsoPorFonte,
)
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.casos_de_uso.aplicar_trafego_do_illumio import aplicar_ligacoes, aplicar_uso
from app.dominio.erros import RegraViolada
from app.dominio.identificadores import normalizar
from tests import apoio_de_ativos as apoio
from tests.test_importacao_bruta import URL, _criar, _entrada, _enviar_tudo
from tests.test_leitor_do_illumio import COLUNAS, PESSOAIS
from tests.test_leitor_do_illumio import _linha as _linha_do_leitor
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

__all__ = ["_cache_limpo", "area", "cliente", "csrf", "sessao"]

COLETA = "2026-12-10"
NOME = "TrafficData 12_10_2026, 4_39_08 PM.csv"
#: Os valores de rede e de pessoa da fixture, e a aplicação sem ativo: nenhum pode aparecer.
PROIBIDOS = (*PESSOAIS, "AEGEA-DC-01")


def _linha(origem: str, destino: str, **campos) -> dict[str, str]:
    return _linha_do_leitor(
        **{"Source Application": origem, "Destination Application": destino, **campos}
    )


def _arquivo(*linhas: dict[str, str]) -> bytes:
    saida = io.StringIO()
    escritor = csv.DictWriter(saida, fieldnames=COLUNAS, lineterminator="\r\n")
    escritor.writeheader()
    escritor.writerows(linhas)
    return saida.getvalue().encode("utf-8")


def _identificador(sessao, ativo_id, valor):
    sessao.add(
        AtivoIdentificador(
            ativo_id=ativo_id,
            tipo="illumio_rotulo_app",
            valor=valor,
            valor_normalizado=normalizar(valor),
        )
    )
    sessao.flush()


@pytest.fixture
def ativos(cliente, csrf, area, sessao):
    s = apoio.sufixo()
    erp = _ativo(cliente, csrf, area, nome=f"ERP Illumio Teste {s}")
    bi = _ativo(cliente, csrf, area, nome=f"BI Illumio Teste {s}")
    _identificador(sessao, erp["id"], f"APP-ERP-{s}")
    _identificador(sessao, bi["id"], f"APP-BI-{s}")
    return erp, bi, f"APP-ERP-{s}", f"APP-BI-{s}"


def _trafego(erp: str, bi: str) -> bytes:
    """ERP → BI em duas portas; BI → ERP; ERP sem ponta; controlador de domínio; uma ruim."""
    return _arquivo(
        _linha(erp, bi, **{"Num Flows": "1234", "Bytes In": "12000000", "Bytes Out": "900000"}),
        _linha(erp, bi, Port="1433", **{"Num Flows": "3", "First Detected": "2026-09-15"}),
        _linha(bi, erp, Port="8080"),
        _linha(erp, ""),
        _linha("AEGEA-DC-01", erp, Port="389", Protocol="17"),
        _linha(erp, bi, **{"Num Flows": "muitos"}),
    )


def _enviar(cliente, csrf, arquivos: list[tuple[str, bytes]], coletado_em=COLETA) -> dict:
    imp = _criar(cliente, csrf, *[_entrada(n, c) for n, c in arquivos], coletado_em=coletado_em)
    assert imp.status_code == 201, imp.text
    imp = imp.json()
    por_nome = dict(arquivos)
    for a in imp["arquivos"]:
        if a["usado"]:
            _enviar_tudo(cliente, csrf, imp["id"], a["id"], por_nome[a["nome"]])
    return cliente.get(f"{URL}/{imp['id']}").json()


def _aplicar(cliente, csrf, iid) -> dict:
    r = cliente.post(f"{URL}/{iid}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def _ligacoes(sessao, origem_id):
    return sessao.scalars(
        select(Dependencia).where(Dependencia.origem_id == origem_id, Dependencia.tipo == "dados")
    ).all()


def test_ca467_par_de_aplicacoes_vira_ligacao_a_confirmar_com_a_evidencia(
    cliente, csrf, sessao, ativos
):
    erp, bi, app_erp, app_bi = ativos
    simulada = _enviar(cliente, csrf, [(NOME, _trafego(app_erp, app_bi))])
    assert simulada["situacao"] == "simulada"
    arquivo = simulada["simulacao"]["por_arquivo"][0]
    assert (arquivo["fonte"], arquivo["tipo"], arquivo["linhas"]) == (
        "illumio",
        "illumio_trafego",
        6,
    )
    assert arquivo["rejeitadas"] == 1
    assert arquivo["sem_correspondencia"] >= 1  # o controlador de domínio, sem ativo
    assert arquivo["outras"] == {"ponta_sem_aplicacao": 1}

    aplicada = _aplicar(cliente, csrf, simulada["id"])
    por_grupo = aplicada["aplicacao"]["por_grupo"]
    assert por_grupo["ligacao_illumio"] == {"ligacoes_sugerida": 2}

    (ida,) = _ligacoes(sessao, erp["id"])
    assert str(ida.destino_id) == bi["id"]
    assert ida.a_confirmar and ida.fonte == "varredura:illumio"
    assert ida.varredura_em == date(2026, 12, 10)
    assert ida.varredura_evidencia == (
        "443/TCP, 1433/TCP; 1.237 fluxos; 12,3 MB; 15/09/2026 a 09/12/2026"
    )
    (volta,) = _ligacoes(sessao, bi["id"])
    assert str(volta.destino_id) == erp["id"]
    assert volta.varredura_evidencia.startswith("8080/TCP; 10 fluxos")

    eventos = sessao.scalars(select(AtivoEvento.texto).where(AtivoEvento.ativo_id == erp["id"]))
    assert "Varredura Illumio de 10/12/2026: 1 sugestão" in list(eventos)


def test_ca467_nenhum_ip_host_ou_usuario_no_banco_no_resumo_no_relatorio_ou_no_log(
    cliente, csrf, sessao, ativos, caplog
):
    caplog.set_level(logging.DEBUG)
    erp, bi, app_erp, app_bi = ativos
    simulada = _enviar(cliente, csrf, [(NOME, _trafego(app_erp, app_bi))])
    area_do_resultado = sessao.execute(
        text("select contagens::text, chave from resultado_da_importacao where importacao_id = :i"),
        {"i": simulada["id"]},
    ).all()
    assert area_do_resultado
    aplicada = _aplicar(cliente, csrf, simulada["id"])
    relatorio = cliente.get(f"/api/importacoes-da-varredura/{aplicada['id']}/relatorio")
    assert relatorio.status_code == 200
    deps = [*_ligacoes(sessao, erp["id"]), *_ligacoes(sessao, bi["id"])]
    eventos = sessao.scalars(
        select(AtivoEvento.texto).where(AtivoEvento.ativo_id.in_([erp["id"], bi["id"]]))
    ).all()
    guardado = " ".join(
        [
            json.dumps(simulada),
            json.dumps(aplicada),
            str(area_do_resultado),
            relatorio.text,
            json.dumps(sessao.get(ImportacaoDaVarredura, aplicada["id"]).resumo_da_simulacao),
            " ".join(str(d.varredura_evidencia) for d in deps),
            " ".join(eventos),
            caplog.text,
        ]
    )
    for proibido in PROIBIDOS:
        assert proibido not in guardado


def test_ca467_aplicar_a_mesma_coleta_de_novo_nao_duplica_e_descartada_nao_volta(
    cliente, csrf, sessao, ativos
):
    erp, bi, app_erp, app_bi = ativos
    conteudo = _trafego(app_erp, app_bi)
    _aplicar(cliente, csrf, _enviar(cliente, csrf, [(NOME, conteudo)])["id"])
    (volta,) = _ligacoes(sessao, bi["id"])
    quem = apoio.usuario_com_papel(sessao, "superusuario")
    chave = sv.DependenciaSugerida(tipo="dados", origem_id=bi["id"], destino_id=erp["id"]).chave()
    sv.registrar_descarte(sessao, bi["id"], sv.ALVO_DEPENDENCIA, chave, volta.fonte, quem.id)
    sessao.delete(volta)
    sessao.flush()

    de_novo = _aplicar(cliente, csrf, _enviar(cliente, csrf, [(NOME, conteudo)])["id"])
    assert de_novo["aplicacao"]["por_grupo"]["ligacao_illumio"] == {
        "ligacoes_igual": 1,
        "ligacoes_ja_descartada": 1,
    }
    assert len(_ligacoes(sessao, erp["id"])) == 1
    assert _ligacoes(sessao, bi["id"]) == []


def test_ca468_dois_trafficdata_identicos_o_segundo_e_repetido_e_nao_conta(
    cliente, csrf, sessao, ativos
):
    erp, _, app_erp, app_bi = ativos
    conteudo = _trafego(app_erp, app_bi)
    copia = "TrafficData 12_10_2026, 4_39_08 PM (1).csv"
    simulada = _enviar(cliente, csrf, [(NOME, conteudo), (copia, conteudo)])
    primeiro, segundo = simulada["arquivos"]
    assert (primeiro["situacao"], segundo["situacao"]) == ("lido", "repetido")
    assert segundo["repetido_de"] == NOME
    assert not segundo["usado"]
    assert [a["linhas"] for a in simulada["simulacao"]["por_arquivo"]] == [6, 0]

    _aplicar(cliente, csrf, simulada["id"])
    (ida,) = _ligacoes(sessao, erp["id"])
    assert "1.237 fluxos" in ida.varredura_evidencia  # contado uma vez só


def test_ca469_uso_em_90_dias_da_fonte_illumio_nas_duas_pontas(cliente, csrf, sessao, ativos):
    erp, bi, app_erp, app_bi = ativos
    aplicada = _aplicar(
        cliente, csrf, _enviar(cliente, csrf, [(NOME, _trafego(app_erp, app_bi))])["id"]
    )
    assert aplicada["aplicacao"]["por_grupo"]["uso_illumio"] == {"uso_sugerida": 2}
    uso_erp = sessao.get(UsoPorFonte, (erp["id"], "illumio"))
    uso_bi = sessao.get(UsoPorFonte, (bi["id"], "illumio"))
    assert uso_erp.com_atividade_90d and uso_bi.com_atividade_90d
    assert uso_erp.coletado_em == date(2026, 12, 10)
    # Todo fluxo com o ERP numa das pontas, inclusive o sem par e o do controlador.
    assert uso_erp.acessos == 1234 + 3 + 10 + 10 + 10
    ficha = cliente.get(f"/api/ativos/{erp['id']}").json()
    assert ficha["uso_90d"]["situacao"] == "sim"
    assert "illumio" in [f["fonte"] for f in ficha["uso_90d"]["fontes"]]


def test_ca469_ultima_deteccao_mais_velha_que_90_dias_e_nao(cliente, csrf, sessao, ativos):
    erp, bi, app_erp, app_bi = ativos
    velho = {"First Detected": "2026-06-01", "Last Detected": "2026-09-10"}
    _aplicar(
        cliente,
        csrf,
        _enviar(cliente, csrf, [(NOME, _arquivo(_linha(app_erp, app_bi, **velho)))])["id"],
    )
    assert sessao.get(UsoPorFonte, (erp["id"], "illumio")).com_atividade_90d is False
    ficha = cliente.get(f"/api/ativos/{erp['id']}").json()
    assert ficha["uso_90d"]["situacao"] == "nao"


def test_ativo_que_saiu_entre_simular_e_aplicar_e_contado(sessao, ativos):
    erp, _, _, _ = ativos
    sumido = uuid4()
    dados = {"fluxos": 10, "ultima": "2026-12-09"}
    linha = SimpleNamespace(
        ativo_id=sumido, outro_ativo_id=erp["id"], coletado_em=date(2026, 12, 10), contagens=dados
    )
    assert aplicar_ligacoes(sessao, [linha], None) == {"ativo_ausente": 1}
    assert aplicar_uso(sessao, [linha], None) == {"ativo_ausente": 1}


def test_ca467_coleta_mais_nova_substitui_a_evidencia(cliente, csrf, sessao, ativos):
    erp, _, app_erp, app_bi = ativos
    _aplicar(cliente, csrf, _enviar(cliente, csrf, [(NOME, _trafego(app_erp, app_bi))])["id"])
    nova = _arquivo(_linha(app_erp, app_bi, Port="5432", **{"Last Detected": "2026-12-19"}))
    aplicada = _aplicar(
        cliente, csrf, _enviar(cliente, csrf, [(NOME, nova)], coletado_em="2026-12-20")["id"]
    )
    assert aplicada["aplicacao"]["por_grupo"]["ligacao_illumio"] == {
        "ligacoes_substituiu_varredura_anterior": 1
    }
    (ida,) = _ligacoes(sessao, erp["id"])
    assert ida.varredura_em == date(2026, 12, 20)
    assert ida.varredura_evidencia.startswith("5432/TCP; 10 fluxos")


def test_ca469_sem_ultima_deteccao_o_uso_nao_e_gravado(cliente, csrf, sessao, ativos):
    erp, _, app_erp, app_bi = ativos
    sem_data = _arquivo(_linha(app_erp, app_bi, **{"First Detected": "", "Last Detected": ""}))
    aplicada = _aplicar(cliente, csrf, _enviar(cliente, csrf, [(NOME, sem_data)])["id"])
    assert aplicada["aplicacao"]["por_grupo"]["uso_illumio"] == {"uso_sem_data": 2}
    assert sessao.get(UsoPorFonte, (erp["id"], "illumio")) is None


def test_ca469_acessos_com_teto_do_banco(sessao, ativos):
    erp, _, _, _ = ativos
    dados = {"fluxos": 2**70, "ultima": "2026-12-09", "sem_ultima": 0}
    linha = SimpleNamespace(
        ativo_id=erp["id"], outro_ativo_id=None, coletado_em=date(2026, 12, 10), contagens=dados
    )
    assert aplicar_uso(sessao, [linha], None) == {"uso_sugerida": 1}
    assert sessao.get(UsoPorFonte, (erp["id"], "illumio")).acessos == 2**63 - 1


def test_falha_de_uma_origem_volta_so_ela_e_o_log_nao_traz_valor(
    sessao, ativos, monkeypatch, caplog
):
    erp, bi, _, _ = ativos

    def recusa(*_a, **_k):
        raise RegraViolada("SEGREDO-DA-LINHA")

    monkeypatch.setattr(sv, "sugerir_dependencia", recusa)
    linha = SimpleNamespace(
        ativo_id=erp["id"],
        outro_ativo_id=bi["id"],
        coletado_em=date(2026, 12, 10),
        contagens={"fluxos": 10, "ultima": "2026-12-09"},
    )
    with caplog.at_level(logging.DEBUG):
        assert aplicar_ligacoes(sessao, [linha], None) == {"ligacoes_com_erro": 1}
    assert "SEGREDO-DA-LINHA" not in caplog.text
    assert "RegraViolada" in caplog.text
    assert _ligacoes(sessao, erp["id"]) == []
