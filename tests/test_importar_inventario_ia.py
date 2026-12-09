"""Importação do Inventário de Agentes de IA pela API (IA-3): CA-01, CA-03 a CA-10, CA-19, CA-28.

O Blob é um dicionário em memória (o caminho real contra o Azurite tem um teste próprio, no fim);
o banco é o Postgres de teste com as migrations.
"""

# ruff: noqa: F401, F811

from __future__ import annotations

import logging
import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.armazenamento import blob
from app.banco.tabelas_inventario_ia import IA_IMPORTACAO, TABELA_DO_TIPO
from app.casos_de_uso import importar_inventario_ia as importar
from app.configuracao import Configuracao
from app.dominio.leitura_do_inventario_ia import ler as ler_arquivo
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import _cache_limpo, _engine, cliente, sessao

FIXTURES = Path(__file__).parent / "fixtures" / "inventario_ia"
URL = "/api/inventario-ia/importacoes"
TIPOS = sorted(p.stem for p in FIXTURES.iterdir() if p.suffix in {".csv", ".html"})


def _conteudo(tipo: str) -> bytes:
    return next(FIXTURES.glob(f"{tipo}.*")).read_bytes()


@pytest.fixture
def guardados(monkeypatch):
    """O Blob em memória: caminho -> bytes."""
    memoria: dict[str, bytes] = {}
    monkeypatch.setattr(
        blob, "guardar", lambda caminho, dados, _tipo: memoria.__setitem__(caminho, dados)
    )
    monkeypatch.setattr(blob, "abrir", lambda caminho: iter([memoria[caminho]]))
    monkeypatch.setattr(
        blob, "listar", lambda prefixo: [c for c in memoria if c.startswith(prefixo)]
    )
    monkeypatch.setattr(blob, "apagar", lambda caminho: memoria.pop(caminho, None))
    return memoria


@pytest.fixture
def limite(monkeypatch):
    """Troca o limite de rejeição da configuração (CA-04 usa 25%)."""

    def trocar(fracao: str) -> None:
        configuracao = Configuracao(_env_file=None, inventario_ia_limite_rejeicao=Decimal(fracao))
        monkeypatch.setattr(importar, "obter_configuracao", lambda: configuracao)

    return trocar


@pytest.fixture
def csrf(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


def _enviar(cliente, csrf, tipo, *, nome=None, conteudo=None, **campos):
    arquivo = (nome or f"{tipo}_2026-11-24.csv", conteudo or _conteudo(tipo), "text/csv")
    resposta = cliente.post(URL, files={"arquivo": arquivo}, data=campos, headers=csrf)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def _acao(cliente, csrf, importacao, acao, esperado=200):
    resposta = cliente.post(f"{URL}/{importacao['id']}/{acao}", headers=csrf)
    assert resposta.status_code == esperado, resposta.text
    return resposta.json()


def _linhas(sessao, tipo, importacao_id):
    tabela = TABELA_DO_TIPO[tipo]
    return sessao.scalar(
        select(func.count()).select_from(tabela).where(tabela.c.importacao_id == importacao_id)
    )


# -- CA-01, CA-04, CA-05 -------------------------------------------------------------------------


def test_os_nove_arquivos_viram_nove_importacoes_concluidas_ou_aguardando(
    cliente, csrf, sessao, guardados, limite
):
    limite("0.25")  # a nota do 09: com 5%, os usuários ativos das fixtures são rejeitados
    resultados = {tipo: _enviar(cliente, csrf, tipo) for tipo in TIPOS}
    assert {r["tipo_arquivo"] for r in resultados.values()} == set(TIPOS)
    estados = {tipo: r["status"] for tipo, r in resultados.items()}
    assert set(estados.values()) <= {"concluido", "aguardando_confirmacao"}, estados
    for tipo, r in resultados.items():
        if r["status"] == "concluido":
            assert r["ativa"] and _linhas(sessao, tipo, r["id"]) == r["linhas_importadas"]


def test_usuarios_ativos_com_limite_de_25_pede_confirmacao_e_importa_quatro(
    cliente, csrf, sessao, guardados, limite
):
    limite("0.25")
    enviada = _enviar(cliente, csrf, "usuarios_ativos")
    assert enviada["status"] == "aguardando_confirmacao" and not enviada["ativa"]
    avisos = {a["codigo"]: a for a in enviada["avisos"]}
    assert avisos["data_dia_mes_trocados"]["linhas"] == 2
    assert avisos["linhas_rejeitadas"]["linhas"] == 1
    assert enviada["linhas_rejeitadas"] == 1 and len(enviada["erros"]) == 1
    assert _linhas(sessao, "usuarios_ativos", enviada["id"]) == 0

    confirmada = _acao(cliente, csrf, enviada, "confirmacao")
    assert confirmada["status"] == "concluido" and confirmada["ativa"]
    assert confirmada["linhas_importadas"] == 4
    assert _linhas(sessao, "usuarios_ativos", enviada["id"]) == 4


def test_com_o_limite_de_5_os_usuarios_ativos_sao_rejeitados(cliente, csrf, guardados):
    rejeitada = _enviar(cliente, csrf, "usuarios_ativos")
    assert rejeitada["status"] == "rejeitado"
    assert rejeitada["motivo_rejeicao"] == "muitas_linhas_rejeitadas"


def test_o_original_fica_guardado_com_sha256_e_metadados_mesmo_rejeitado(cliente, csrf, guardados):
    conteudo = b"coluna,que,ninguem,conhece\n1,2,3,4\n"
    rejeitada = _enviar(cliente, csrf, "x", nome="qualquer.csv", conteudo=conteudo)
    assert rejeitada["status"] == "rejeitado" and rejeitada["tipo_arquivo"] is None
    assert rejeitada["motivo_rejeicao"] == "tipo_nao_reconhecido"
    assert "cabeçalho" in rejeitada["mensagem"]
    import hashlib

    assert rejeitada["sha256"] == hashlib.sha256(conteudo).hexdigest()
    assert rejeitada["tamanho_bytes"] == len(conteudo)
    assert rejeitada["nome_arquivo"] == "qualquer.csv"
    assert rejeitada["enviado_por"] == "Pessoa de Teste"
    [caminho] = guardados
    assert guardados[caminho] == conteudo and rejeitada["id"] in caminho


def test_data_de_referencia_vem_do_nome_ou_do_formulario(cliente, csrf, guardados):
    pelo_nome = _enviar(cliente, csrf, "consumo_agente", nome="consumo_2026-10-31.csv")
    assert pelo_nome["data_referencia"] == "2026-10-31"
    escolhida = _enviar(cliente, csrf, "consumo_ambiente", data_referencia="2026-11-20")
    assert escolhida["data_referencia"] == "2026-11-20"


def test_tipo_escolhido_diferente_do_detectado_e_rejeitado(cliente, csrf, guardados):
    r = _enviar(cliente, csrf, "consumo_agente", tipo_arquivo="consumo_usuario")
    assert r["status"] == "rejeitado" and r["motivo_rejeicao"] == "tipo_divergente"


def test_aspas_sem_fechar_rejeitam_com_linha_e_coluna(cliente, csrf, guardados):
    conteudo = _conteudo("consumo_agente").rstrip() + b'\r\n"sem fechar,1,2'
    r = _enviar(cliente, csrf, "consumo_agente", conteudo=conteudo)
    assert r["status"] == "rejeitado" and r["motivo_rejeicao"] == "arquivo_ilegivel"
    assert "linha" in r["mensagem"] and "coluna" in r["mensagem"]


# -- CA-06, CA-07, CA-08, CA-09 -------------------------------------------------------------------


def test_reenviar_o_mesmo_arquivo_pede_confirmacao_e_cancelar_mantem_a_ativa(
    cliente, csrf, sessao, guardados
):
    primeira = _enviar(cliente, csrf, "consumo_agente")
    assert primeira["status"] == "concluido"
    segunda = _enviar(cliente, csrf, "consumo_agente")
    assert segunda["status"] == "aguardando_confirmacao"
    assert [a["codigo"] for a in segunda["avisos"]] == ["arquivo_repetido"]
    cancelada = _acao(cliente, csrf, segunda, "cancelamento")
    assert cancelada["status"] == "cancelado"
    assert cliente.get(f"{URL}/{primeira['id']}", headers=csrf).json()["ativa"]
    _acao(cliente, csrf, segunda, "confirmacao", esperado=409)


def test_data_anterior_a_da_ativa_pede_confirmacao(cliente, csrf, guardados):
    _enviar(cliente, csrf, "consumo_agente", data_referencia="2026-11-24")
    conteudo = _conteudo("consumo_agente") + b"\r\n"
    anterior = _enviar(
        cliente, csrf, "consumo_agente", conteudo=conteudo, data_referencia="2026-11-01"
    )
    assert [a["codigo"] for a in anterior["avisos"]] == ["data_referencia_anterior"]


def test_confirmar_depois_de_outra_ficar_ativa_mostra_o_aviso_novo(cliente, csrf, guardados):
    """Aviso que surgiu depois do envio volta a pedir confirmação, em vez de passar calado."""
    _enviar(cliente, csrf, "consumo_agente")
    repetida = _enviar(cliente, csrf, "consumo_agente")
    assert [a["codigo"] for a in repetida["avisos"]] == ["arquivo_repetido"]
    conteudo = _conteudo("consumo_agente") + b"\r\n"
    _enviar(cliente, csrf, "consumo_agente", conteudo=conteudo, data_referencia="2026-11-30")
    de_novo = _acao(cliente, csrf, repetida, "confirmacao")
    assert de_novo["status"] == "aguardando_confirmacao"
    assert "data_referencia_anterior" in [a["codigo"] for a in de_novo["avisos"]]
    assert _acao(cliente, csrf, repetida, "confirmacao")["status"] == "concluido"


def test_erro_inesperado_na_leitura_vira_falhou_e_o_original_fica(
    cliente, csrf, guardados, monkeypatch
):
    def quebra(*_):
        raise RuntimeError("valor de uma celula")

    monkeypatch.setattr(importar.leitura, "ler", quebra)
    falha = _enviar(cliente, csrf, "consumo_agente")
    assert falha["status"] == "falhou" and falha["mensagem"]
    assert "celula" not in falha["mensagem"] and len(guardados) == 1


def test_erro_de_banco_na_avaliacao_vira_falhou(cliente, csrf, guardados, monkeypatch):
    def quebra(sessao, *_):
        sessao.execute(text("select 1/0"))

    monkeypatch.setattr(importar, "_avisos", quebra)
    falha = _enviar(cliente, csrf, "consumo_agente")
    assert falha["status"] == "falhou" and len(guardados) == 1


def test_extensao_que_nao_e_csv_nem_html_e_422(cliente, csrf, guardados):
    arquivo = ("programa.exe", _conteudo("consumo_agente"), "text/csv")
    resposta = cliente.post(URL, files={"arquivo": arquivo}, headers=csrf)
    assert resposta.status_code == 422 and ".csv" in resposta.json()["detalhe"]
    assert not guardados


def test_carga_que_falha_no_meio_fica_em_falhou_sem_linhas_e_a_ativa_nao_muda(
    cliente, csrf, sessao, guardados, monkeypatch
):
    ativa = _enviar(cliente, csrf, "consumo_agente")
    original = importar._inserir_linhas

    def quebra_no_meio(s, tabela, importacao_id, linhas):
        original(s, tabela, importacao_id, linhas[:1])
        s.execute(text("select 1/0"))

    monkeypatch.setattr(importar, "_inserir_linhas", quebra_no_meio)
    conteudo = _conteudo("consumo_agente") + b"\r\n"
    falha = _enviar(cliente, csrf, "consumo_agente", conteudo=conteudo)
    assert falha["status"] == "falhou" and not falha["ativa"] and falha["mensagem"]
    assert _linhas(sessao, "consumo_agente", falha["id"]) == 0
    assert cliente.get(f"{URL}/{ativa['id']}", headers=csrf).json()["ativa"]


def test_durante_a_carga_vale_a_anterior_e_reativar_troca_de_volta(
    cliente, csrf, sessao, guardados
):
    primeira = _enviar(cliente, csrf, "consumo_agente")
    segunda = _enviar(
        cliente, csrf, "consumo_agente", conteudo=_conteudo("consumo_agente") + b"\r\n"
    )
    assert segunda["status"] == "concluido" and segunda["ativa"]
    assert not cliente.get(f"{URL}/{primeira['id']}", headers=csrf).json()["ativa"]

    reativada = _acao(cliente, csrf, primeira, "ativacao")
    assert reativada["ativa"] and reativada["status"] == "concluido"
    assert not cliente.get(f"{URL}/{segunda['id']}", headers=csrf).json()["ativa"]
    ativas = sessao.scalar(
        select(func.count()).where(
            IA_IMPORTACAO.c.tipo_arquivo == "consumo_agente", IA_IMPORTACAO.c.ativa
        )
    )
    assert ativas == 1
    _acao(cliente, csrf, primeira, "ativacao", esperado=409)


def test_outra_importacao_do_mesmo_tipo_em_andamento_leva_409(cliente, csrf, guardados):
    with _engine.connect() as outra:
        outra.execute(
            text(
                "select pg_advisory_xact_lock("
                "hashtext('ia_importacao'), hashtext('consumo_agente'))"
            )
        )
        resposta = cliente.post(
            URL,
            files={"arquivo": ("c.csv", _conteudo("consumo_agente"), "text/csv")},
            headers=csrf,
        )
        outra.rollback()
    assert resposta.status_code == 409
    assert "em andamento" in resposta.json()["detalhe"]


# -- retenção ------------------------------------------------------------------------------------


def test_retencao_deixa_linhas_so_nas_cinco_concluidas_mais_recentes_e_na_ativa(
    cliente, csrf, sessao, guardados
):
    enviadas = [
        _enviar(cliente, csrf, "consumo_agente", conteudo=_conteudo("consumo_agente") + b"\r\n" * n)
        for n in range(7)
    ]
    for r in enviadas[1:]:
        if r["status"] == "aguardando_confirmacao":
            _acao(cliente, csrf, r, "confirmacao")
    com_linhas = [r["id"] for r in enviadas if _linhas(sessao, "consumo_agente", r["id"])]
    assert com_linhas == [r["id"] for r in enviadas[2:]]
    resposta = cliente.post(f"{URL}/{enviadas[0]['id']}/ativacao", headers=csrf)
    assert resposta.status_code == 409 and "retenção" in resposta.json()["detalhe"]


def test_originais_com_mais_de_doze_meses_saem_do_blob(guardados):
    guardados.update({"inventario-ia/2025/11/a/x.csv": b"1", "inventario-ia/2025/12/b/y.csv": b"2"})
    importar._apagar_originais_antigos(date(2026, 12, 8))
    assert list(guardados) == ["inventario-ia/2025/12/b/y.csv"]


def test_falha_do_blob_na_retencao_nao_derruba_a_importacao(monkeypatch, caplog):
    def falha(_prefixo):
        raise RuntimeError("fora do ar")

    monkeypatch.setattr(blob, "listar", falha)
    with caplog.at_level(logging.WARNING, logger="painel_tecnologia"):
        importar._apagar_originais_antigos(date(2026, 12, 8))
    assert "RuntimeError" in caplog.text


# -- leitura: tipos, histórico, ficha da importação ----------------------------------------------


def test_tipos_dizem_a_situacao_de_cada_fonte(cliente, csrf, guardados):
    _enviar(cliente, csrf, "inventario_agentes", data_referencia="2026-11-24")
    _enviar(cliente, csrf, "consumo_agente", data_referencia="2026-10-01")
    tipos = {t["tipo_arquivo"]: t for t in cliente.get(f"{URL}/tipos", headers=csrf).json()}
    assert list(tipos) == list(TIPOS_NA_ORDEM)
    assert tipos["consumo_agente"]["situacao"] == "desatualizado"
    assert tipos["consumo_usuario"]["situacao"] == "nao_enviado"
    assert tipos["consumo_usuario"]["importacao_ativa"] is None
    assert tipos["inventario_agentes"]["situacao"] in {"carregado", "carregado_com_aviso"}
    assert tipos["classificacao_base360"]["assinatura"] == []
    assert tipos["classificacao_base360"]["extensoes"] == [".html"]


TIPOS_NA_ORDEM = (
    "inventario_agentes",
    "declarativos_usuarios_agentes",
    "declarativos_agentes",
    "declarativos_usuarios",
    "usuarios_ativos",
    "consumo_ambiente",
    "consumo_agente",
    "consumo_usuario",
    "classificacao_base360",
)


def test_historico_pagina_e_filtra(cliente, csrf, guardados):
    for tipo in ("consumo_agente", "consumo_ambiente", "consumo_usuario"):
        _enviar(cliente, csrf, tipo)
    pagina = cliente.get(URL, params={"tamanho": 2}, headers=csrf).json()
    assert pagina["total"] >= 3 and len(pagina["itens"]) == 2 and pagina["tamanho"] == 2
    so_um = cliente.get(URL, params={"tipo_arquivo": "consumo_ambiente"}, headers=csrf).json()
    assert {i["tipo_arquivo"] for i in so_um["itens"]} == {"consumo_ambiente"}
    concluidas = cliente.get(URL, params={"status": "concluido"}, headers=csrf).json()
    assert {i["status"] for i in concluidas["itens"]} == {"concluido"}
    assert cliente.get(URL, params={"tamanho": 101}, headers=csrf).status_code == 422


def test_importacao_que_nao_existe_e_404(cliente, csrf):
    falsa = "00000000-0000-0000-0000-000000000000"
    assert cliente.get(f"{URL}/{falsa}", headers=csrf).status_code == 404
    assert cliente.post(f"{URL}/{falsa}/confirmacao", headers=csrf).status_code == 404


def test_arquivo_vazio_ou_acima_do_teto_e_422(cliente, csrf, guardados, monkeypatch):
    vazio = cliente.post(URL, files={"arquivo": ("v.csv", b"", "text/csv")}, headers=csrf)
    assert vazio.status_code == 422
    pequena = Configuracao(_env_file=None, inventario_ia_tamanho_maximo=10)
    monkeypatch.setattr(importar, "obter_configuracao", lambda: pequena)
    monkeypatch.setattr("app.api.inventario_ia.obter_configuracao", lambda: pequena)
    grande = cliente.post(URL, files={"arquivo": ("g.csv", b"x" * 11, "text/csv")}, headers=csrf)
    assert grande.status_code == 422 and "limite" in grande.json()["detalhe"]
    assert not guardados


# -- CA-10, CA-19, CA-28 -------------------------------------------------------------------------


def test_so_quem_importa_chama_as_rotas(cliente, sessao, guardados):
    comum = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"{URL}/tipos", headers=comum).status_code == 403
    assert cliente.get(URL, headers=comum).status_code == 403
    enviada = cliente.post(
        URL, files={"arquivo": ("c.csv", _conteudo("consumo_agente"), "text/csv")}, headers=comum
    )
    assert enviada.status_code == 403 and not guardados


def _instrucoes() -> list[str]:
    lido = ler_arquivo(_conteudo("inventario_agentes"))
    return [linha["instrucoes"] for linha in lido.linhas if linha.get("instrucoes")]


def test_nenhuma_rota_de_importacao_devolve_as_instrucoes_nem_o_log_guarda_dado(
    cliente, csrf, guardados, caplog
):
    instrucoes = _instrucoes()
    assert instrucoes, "a fixture do inventário precisa ter instruções para o teste valer"
    nomes = [
        linha["nome"]
        for linha in ler_arquivo(_conteudo("inventario_agentes")).linhas
        if linha.get("nome")
    ]
    with caplog.at_level(logging.DEBUG, logger="painel_tecnologia"):
        respostas = [_enviar(cliente, csrf, tipo) for tipo in TIPOS]
    corpos = [
        cliente.get(f"{URL}/tipos", headers=csrf).text,
        cliente.get(URL, params={"tamanho": 100}, headers=csrf).text,
        *(cliente.get(f"{URL}/{r['id']}", headers=csrf).text for r in respostas),
    ]
    for corpo in corpos:
        assert not any(trecho in corpo for trecho in instrucoes)
    mensagens = [registro.getMessage() for registro in caplog.records]
    assert any("estado=concluido" in m for m in mensagens)
    for mensagem in mensagens:
        assert "@" not in mensagem
        assert not any(trecho in mensagem for trecho in instrucoes + nomes)


# -- o Blob de verdade ---------------------------------------------------------------------------

AZURITE = os.environ.get("BLOB_URL_TESTE", "")


@pytest.mark.skipif(not AZURITE, reason="BLOB_URL_TESTE não definido")
def test_o_original_vai_e_volta_do_azurite(cliente, csrf, monkeypatch, limite):
    configuracao = Configuracao(
        _env_file=None, blob_url=AZURITE, blob_contenedor="inventario-ia-teste"
    )
    monkeypatch.setattr(blob, "obter_configuracao", lambda: configuracao)
    limite("0.25")
    enviada = _enviar(cliente, csrf, "usuarios_ativos")
    assert enviada["status"] == "aguardando_confirmacao"
    assert _acao(cliente, csrf, enviada, "confirmacao")["status"] == "concluido"
    assert any(enviada["id"] in c for c in blob.listar(blob.PASTA_DO_INVENTARIO_IA))


def test_a_rota_de_envio_e_rota_de_arquivo_com_teto_proprio():
    """Fila de arquivos (envio e confirmação, que relê o original), sessão antes do corpo, teto."""
    from app.api.sessao_antes_do_corpo import ENVIOS
    from app.seguranca.limite_de_concorrencia import _ARQUIVOS
    from app.seguranca.protecao_http import teto_do_caminho

    assert ENVIOS.match(URL) and _ARQUIVOS.match(URL)
    assert _ARQUIVOS.match(f"{URL}/x/confirmacao") and not _ARQUIVOS.match(f"{URL}/tipos")
    assert not ENVIOS.match(f"{URL}/tipos") and not ENVIOS.match(f"{URL}/x/confirmacao")
    assert teto_do_caminho(URL, 501 * 2**20, 2**20) == 51 * 2**20
    assert teto_do_caminho(f"{URL}/x/confirmacao", 501 * 2**20, 2**20) == 2**20
