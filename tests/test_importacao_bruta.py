"""Importação bruta da varredura (1A): criar, enviar em partes, retomar, ler em fluxo e aplicar.

Arquivos sintéticos só: nenhum dado de varredura real entra no repositório.
"""

# ruff: noqa: F401, F811

import asyncio
import csv
import io
import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import event, select

from app.api import limpeza_periodica, sessao_antes_do_corpo
from app.banco.tabelas_ativos import (
    ArquivoDaImportacao,
    Ativo,
    AtivoIdentificador,
    ImportacaoDaVarredura,
    ResultadoDaImportacao,
    SugestaoDeIdentificador,
)
from app.casos_de_uso import importar_varredura_bruta as casos
from app.dominio import arquivo_bruto as regra
from app.dominio import leitor_de_varredura as leitura
from app.dominio.leitor_de_varredura import Achado, Casamento, Contagem, Identificador, Ponta
from app.seguranca import limite_de_concorrencia, protecao_http
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

URL = "/api/importacoes-da-varredura/brutas"
JOBS = ("\ufeffjobId;job;descricao;executaComo;tags;execucoes90d;ultimaExecucao;"
        "ultimoResultado")
COLUNAS = "\ufeffcatalogo;schema;tabela;coluna;posicao;tipo;aceitaNulo;comentario"


def _jobs(*linhas: str) -> bytes:
    return ("\r\n".join([JOBS, *linhas]) + "\r\n").encode("utf-8")


def _linha(job_id: str, job: str = "carga", quem: str = "app-1", execucoes: int = 3,
           ultima: str = "2026-11-01") -> str:
    return f"{job_id};{job};descrição;{quem};;{execucoes};{ultima};SUCCESS"


def _partes(conteudo: bytes) -> list[bytes]:
    return [conteudo[i:i + regra.PARTE] for i in range(0, len(conteudo), regra.PARTE)]


def _entrada(nome: str, conteudo: bytes, **extra) -> dict:
    hashes = [regra.hash_da_parte(p) for p in _partes(conteudo)]
    cabecalho = conteudo.split(b"\n", 1)[0].rstrip(b"\r").decode("utf-8", "replace")
    return {"nome": nome, "tamanho": len(conteudo), "cabecalho": cabecalho,
            "sha256": regra.hash_do_arquivo(hashes), **extra}


def _criar(cliente, csrf, *arquivos, coletado_em="2026-11-04"):
    return cliente.post(URL, json={"arquivos": list(arquivos), "coletado_em": coletado_em},
                        headers=csrf)


def _enviar(cliente, csrf, iid, aid, numero, parte, sha=None):
    cabecalhos = {**csrf, "Content-Type": "application/octet-stream",
                  "X-Parte-Sha256": sha or regra.hash_da_parte(parte)}
    return cliente.put(f"{URL}/{iid}/arquivos/{aid}/partes/{numero}", content=parte,
                       headers=cabecalhos)


def _enviar_tudo(cliente, csrf, iid, aid, conteudo):
    r = None
    for n, parte in enumerate(_partes(conteudo), start=1):
        r = _enviar(cliente, csrf, iid, aid, n, parte)
        assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def partes_pequenas(monkeypatch):
    """Partes de 64 bytes: o mesmo fluxo de 8 MiB, com arquivos pequenos."""
    monkeypatch.setattr(regra, "PARTE", 64)


# -- criar: CA-452, CA-454 ------------------------------------------------------------------


def test_ca452_criar_classifica_cada_arquivo_pelo_cabecalho(cliente, csrf):
    jobs = _jobs(_linha("1"))
    colunas = (COLUNAS + "\r\nc;s;t;x;1;int;true;\r\n").encode()
    r = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs), _entrada("dbx_colunas.csv", colunas),
               _entrada("_manifest.jsonl", b'{"arquivo": "dbx_jobs.csv"}\n'))
    assert r.status_code == 201, r.text
    imp = r.json()
    assert imp["tipo"] == "bruta" and imp["situacao"] == "recebendo"
    assert imp["aplicar_ate"] is None
    a, b, c = imp["arquivos"]
    assert (a["tipo"], a["fonte"], a["situacao"], a["usado"]) == ("dbx_jobs", "databricks",
                                                                 "aguardando", True)
    assert (a["partes"], a["recebidas"], a["proxima_parte"]) == (1, 0, 1)
    assert a["coletado_em"] == "2026-11-04"
    assert (b["situacao"], b["usado"], b["proxima_parte"]) == ("nao_usado", False, None)
    assert (c["situacao"], c["usado"], c["tipo"]) == ("recusado", False, None)
    assert c["motivo"] == regra.NAO_RECONHECIDO


def test_ca452_sem_arquivo_usado_e_422_com_a_lista(cliente, csrf):
    colunas = (COLUNAS + "\r\n").encode()
    r = _criar(cliente, csrf, _entrada("dbx_colunas.csv", colunas))
    assert r.status_code == 422
    assert r.json()["detalhe"] == casos.NENHUM_PARA_ENVIAR
    assert r.json()["arquivos"][0]["situacao"] == "nao_usado"


def test_ca452_illumio_salvo_pelo_excel_e_recusado_com_a_frase(cliente, csrf):
    illumio = next(t for t in regra.TIPOS if t.fonte == "illumio")
    excel = f'"{",".join(sorted(illumio.colunas))}",,,,\r\n'.encode()
    r = _criar(cliente, csrf, _entrada("TrafficData.csv", excel), _entrada("dbx_jobs.csv",
                                                                            _jobs(_linha("1"))))
    assert r.status_code == 201
    assert r.json()["arquivos"][0]["motivo"] == regra.REGRAVADO_PELO_EXCEL


def test_s4_a_data_da_coleta_nao_se_inventa(cliente, csrf):
    r = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha("1"))), coletado_em=None)
    assert r.status_code == 422
    assert r.json()["campo"] == "arquivos.0.coletado_em"
    assert "data da coleta" in r.json()["detalhe"]
    amanha = (datetime.now(UTC).date() + timedelta(days=2)).isoformat()
    r = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha("1")), coletado_em=amanha))
    assert r.status_code == 422 and "futuro" in r.json()["detalhe"]


def test_ca454_o_mesmo_arquivo_duas_vezes_e_avisado_e_lido_uma_vez(cliente, csrf):
    jobs = _jobs(_linha("1"))
    r = _criar(cliente, csrf, _entrada("C:\\a\\dbx_jobs.csv", jobs),
               _entrada("dbx_jobs (1).csv", jobs))
    primeiro, segundo = r.json()["arquivos"]
    assert primeiro["situacao"] == "aguardando"
    assert (segundo["situacao"], segundo["repetido_de"]) == ("repetido", "dbx_jobs.csv")
    r = _enviar(cliente, csrf, r.json()["id"], segundo["id"], 1, jobs)
    assert r.status_code == 409


def test_ca454_arquivo_de_importacao_aplicada_avisa_e_le_de_novo(cliente, csrf):
    jobs = _jobs(_linha("1"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], jobs)
    assert cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf).status_code == 200

    outra = _criar(cliente, csrf, _entrada("dbx_jobs_copia.csv", jobs)).json()
    arquivo = outra["arquivos"][0]
    assert arquivo["situacao"] == "aguardando"
    assert arquivo["aplicado_antes"]["nome"] == "dbx_jobs.csv"


def test_nome_sem_caminho_e_sem_inicio_de_formula(cliente, csrf):
    r = _criar(cliente, csrf, _entrada("../../-=dbx_jobs.csv", _jobs(_linha("1"))))
    assert r.json()["arquivos"][0]["nome"] == "_dbx_jobs.csv"


@pytest.mark.parametrize(
    "ajuste",
    [{"tamanho": 0}, {"tamanho": regra.TAMANHO_MAXIMO + 1}, {"sha256": "A" * 64},
     {"nome": ""}, {"cabecalho": "x" * (regra.CABECALHO_MAXIMO + 1)}],
)
def test_limites_da_entrada(cliente, csrf, ajuste):
    r = _criar(cliente, csrf, {**_entrada("dbx_jobs.csv", _jobs(_linha("1"))), **ajuste})
    assert r.status_code == 422


def test_ate_cem_arquivos(cliente, csrf):
    um = _entrada("dbx_jobs.csv", _jobs(_linha("1")))
    r = cliente.post(URL, json={"arquivos": [um] * 101, "coletado_em": "2026-11-04"},
                     headers=csrf)
    assert r.status_code == 422


def test_cem_cabecalhos_no_maximo_cabem_no_corpo_do_pedido(cliente, csrf):
    # Cem arquivos com o maior cabeçalho aceito passam pelo teto de 1 MB das rotas em JSON e
    # chegam à regra (todos irreconhecíveis), em vez de cair num 413 sem frase.
    grande = {**_entrada("x.csv", _jobs()), "cabecalho": "y" * regra.CABECALHO_MAXIMO}
    r = cliente.post(URL, json={"arquivos": [grande] * regra.ARQUIVOS_POR_IMPORTACAO,
                                "coletado_em": "2026-11-04"}, headers=csrf)
    assert r.status_code == 422, r.status_code
    assert r.json()["detalhe"] == casos.NENHUM_PARA_ENVIAR


def test_o_teto_do_cabecalho_e_em_bytes(cliente, csrf):
    largo = "ç" * (regra.CABECALHO_MAXIMO // 2 + 1)
    r = _criar(cliente, csrf, {**_entrada("dbx_jobs.csv", _jobs(_linha("1"))), "cabecalho": largo})
    assert r.status_code == 422


def test_cabecalho_com_caractere_nulo_nao_chega_ao_banco(cliente, csrf):
    entrada = {**_entrada("dbx_jobs.csv", _jobs(_linha("1"))), "cabecalho": JOBS + ";a\u0000b"}
    r = _criar(cliente, csrf, entrada)
    assert 400 <= r.status_code < 500


def test_s4_a_data_da_importacao_no_futuro_e_recusada(cliente, csrf):
    amanha = (datetime.now(UTC).date() + timedelta(days=2)).isoformat()
    r = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha("1")),
                                       coletado_em="2026-11-01"), coletado_em=amanha)
    assert r.status_code == 422 and "futuro" in r.json()["detalhe"]


def test_ca453_coluna_a_mais_no_cabecalho_nao_fica_guardada(cliente, csrf, sessao):
    # O nome de uma coluna desconhecida pode ser um dado pessoal: guarda-se só a posição.
    conteudo = (JOBS + ";fulano@exemplo.com\r\n" + _linha("1") + ";x\r\n").encode()
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    aid = imp["arquivos"][0]["id"]
    assert "fulano" not in " ".join(sessao.get(ArquivoDaImportacao, aid).colunas)
    assert _enviar_tudo(cliente, csrf, imp["id"], aid, conteudo)["situacao"] == "lido"


def test_nome_longo_da_importacao_guarda_o_sufixo(cliente, csrf):
    nome = "a" * 251 + ".csv"
    imp = _criar(cliente, csrf, _entrada(nome, _jobs(_linha("1"))),
                 _entrada("dbx_jobs.csv", _jobs(_linha("2")))).json()
    assert imp["nome_do_arquivo"].endswith(" e mais 1")
    assert len(imp["nome_do_arquivo"]) <= 255


def test_nome_e_tamanho_da_importacao_contam_so_os_arquivos_enviados(cliente, csrf):
    jobs = _jobs(_linha("1"))
    colunas = (COLUNAS + "\r\nc;s;t;x;1;int;true;\r\n").encode()
    imp = _criar(cliente, csrf, _entrada("dbx_colunas.csv", colunas),
                 _entrada("dbx_jobs.csv", jobs)).json()
    assert (imp["nome_do_arquivo"], imp["tamanho"]) == ("dbx_jobs.csv", len(jobs))


# -- partes: CA-449, CA-450 -----------------------------------------------------------------


def test_ca449_arquivo_maior_que_10_mb_sobe_em_partes_de_8_mib(cliente, csrf):
    linha = _linha("1", job="j" * 60) + "\r\n"
    corpo = (linha * (11 * 1024 * 1024 // len(linha))).encode()
    conteudo = (JOBS + "\r\n").encode() + corpo
    assert len(conteudo) > 10 * 1024 * 1024
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    arquivo = imp["arquivos"][0]
    assert arquivo["partes"] == 2
    primeira = _enviar(cliente, csrf, imp["id"], arquivo["id"], 1, _partes(conteudo)[0])
    assert primeira.status_code == 200
    assert (primeira.json()["recebidas"], primeira.json()["proxima_parte"]) == (1, 2)
    assert primeira.json()["situacao"] == "recebendo"
    ultima = _enviar(cliente, csrf, imp["id"], arquivo["id"], 2, _partes(conteudo)[1]).json()
    assert ultima["situacao"] == "lido"
    assert ultima["situacao_da_importacao"] == "simulada"
    assert ultima["linhas"] == conteudo.count(b"\n") - 1


def test_ca449_parte_sem_octet_stream_e_415(cliente, csrf):
    jobs = _jobs(_linha("1"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    r = cliente.put(f"{URL}/{imp['id']}/arquivos/{imp['arquivos'][0]['id']}/partes/1",
                    content=jobs, headers={**csrf, "Content-Type": "text/csv",
                                           "X-Parte-Sha256": regra.hash_da_parte(jobs)})
    assert r.status_code == 415


def test_ca449_parte_acima_de_8_mib_e_413(cliente, csrf):
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha("1")))).json()
    grande = b"x" * (regra.PARTE + 1)
    r = _enviar(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], 1, grande)
    assert r.status_code == 413
    assert "8 MiB" in r.json()["detalhe"]


def test_ca449_o_teto_do_corpo_da_parte_e_proprio():
    caminho = f"{URL}/x/arquivos/y/partes/1"
    assert protecao_http.teto_do_caminho(caminho, 10**9, 1024) == regra.PARTE + 64 * 1024
    assert protecao_http.teto_do_caminho(f"{URL}/x/arquivos/y", 10**9, 1024) == 1024


def test_ca449_a_parte_esta_nas_tres_listas_de_envio():
    caminho = f"{URL}/x/arquivos/y/partes/3"
    assert sessao_antes_do_corpo.ENVIOS.match(caminho)
    assert limite_de_concorrencia._ARQUIVOS.match(caminho)
    assert protecao_http._fora_do_limite_de_corpo(caminho)


def test_ca455_parte_sem_token_anti_csrf_e_recusada_antes_do_corpo(cliente, csrf):
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha("1")))).json()
    r = cliente.put(f"{URL}/{imp['id']}/arquivos/{imp['arquivos'][0]['id']}/partes/1",
                    content=b"x", headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 403


def test_ca450_retomar_repetir_e_fora_de_ordem(cliente, csrf, partes_pequenas):
    conteudo = _jobs(*[_linha(str(i)) for i in range(6)])
    partes = _partes(conteudo)
    assert len(partes) >= 4
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    iid, aid = imp["id"], imp["arquivos"][0]["id"]
    assert _enviar(cliente, csrf, iid, aid, 1, partes[0]).status_code == 200

    # A tela caiu: o GET diz onde continuar.
    lido = cliente.get(f"{URL}/{iid}").json()["arquivos"][0]
    assert (lido["recebidas"], lido["proxima_parte"]) == (1, 2)

    repetida = _enviar(cliente, csrf, iid, aid, 1, partes[0])
    assert repetida.status_code == 200 and repetida.json()["recebidas"] == 1

    fora = _enviar(cliente, csrf, iid, aid, 3, partes[2])
    assert fora.status_code == 409 and fora.json()["proxima_parte"] == 2

    outra = _enviar(cliente, csrf, iid, aid, 1, partes[1][: len(partes[0])])
    assert outra.status_code == 409 and outra.json()["proxima_parte"] == 2

    corrompida = _enviar(cliente, csrf, iid, aid, 2, partes[1], sha=regra.hash_da_parte(b"x"))
    assert corrompida.status_code == 422
    assert corrompida.json()["detalhe"] == regra.PARTE_CORROMPIDA

    curta = _enviar(cliente, csrf, iid, aid, 2, partes[1][:-1])
    assert curta.status_code == 422

    sem_hash = cliente.put(f"{URL}/{iid}/arquivos/{aid}/partes/2", content=partes[1],
                           headers={**csrf, "Content-Type": "application/octet-stream"})
    assert sem_hash.status_code == 422 and sem_hash.json()["campo"] == "X-Parte-Sha256"

    for n, parte in enumerate(partes[1:], start=2):
        assert _enviar(cliente, csrf, iid, aid, n, parte).status_code == 200
    final = cliente.get(f"{URL}/{iid}").json()
    assert final["situacao"] == "simulada"
    assert final["linhas"] == 6
    assert final["arquivos"][0]["proxima_parte"] is None
    assert final["aplicar_ate"] is not None
    # A última parte repetida depois de fechar (resposta perdida) continua 200.
    assert _enviar(cliente, csrf, iid, aid, len(partes), partes[-1]).status_code == 200


def test_ca450_arquivo_que_mudou_durante_o_envio_falha(cliente, csrf, partes_pequenas, sessao):
    conteudo = _jobs(*[_linha(str(i)) for i in range(3)])
    entrada = _entrada("dbx_jobs.csv", conteudo)
    imp = _criar(cliente, csrf, {**entrada, "sha256": "0" * 64}).json()
    r = _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    assert r["situacao"] == "falhou" and r["motivo"] == casos.ARQUIVO_MUDOU
    assert r["situacao_da_importacao"] == "falhou"


def test_ca450_envio_parado_ha_mais_de_24h_falha_e_apaga_o_resto(cliente, csrf, sessao,
                                                                partes_pequenas):
    conteudo = _jobs(*[_linha(str(i)) for i in range(4)])
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    iid, aid = imp["id"], imp["arquivos"][0]["id"]
    _enviar(cliente, csrf, iid, aid, 1, _partes(conteudo)[0])
    antes = datetime.now(UTC) - timedelta(hours=25)
    sessao.get(ImportacaoDaVarredura, iid).simulada_em = antes
    sessao.get(ArquivoDaImportacao, aid).atualizado_em = antes
    sessao.flush()
    lido = cliente.get(f"{URL}/{iid}").json()
    assert lido["situacao"] == "falhou"
    assert lido["arquivos"][0]["motivo"] == casos.PAROU
    sessao.expire_all()
    assert sessao.get(ArquivoDaImportacao, aid).resto == b""


def test_ca450_o_historico_fecha_o_envio_parado_e_apaga_o_resto(cliente, csrf, sessao,
                                                               partes_pequenas):
    # Ninguém voltou à importação parada: abrir o histórico basta para nada ficar guardado.
    conteudo = _jobs(*[_linha(str(i)) for i in range(4)])
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    iid, aid = imp["id"], imp["arquivos"][0]["id"]
    _enviar(cliente, csrf, iid, aid, 1, _partes(conteudo)[0])
    antes = datetime.now(UTC) - timedelta(hours=25)
    sessao.get(ImportacaoDaVarredura, iid).simulada_em = antes
    sessao.get(ArquivoDaImportacao, aid).atualizado_em = antes
    sessao.flush()
    historico = cliente.get("/api/importacoes-da-varredura")
    assert historico.status_code == 200
    assert next(x for x in historico.json() if x["id"] == iid)["situacao"] == "falhou"
    sessao.expire_all()
    assert sessao.get(ArquivoDaImportacao, aid).resto == b""


# -- leitura em fluxo e defeitos: CA-451 ----------------------------------------------------


def test_ca451_linha_entre_partes_com_aspas_e_acento_e_lida_uma_vez(cliente, csrf,
                                                                   partes_pequenas):
    linhas = [_linha("1", job='"carga com ; e\nquebra"'), _linha("2", job="ação"),
              _linha("3", job="água ç")]
    conteudo = _jobs(*linhas)
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    r = _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    assert (r["situacao"], r["linhas"]) == ("lido", 3)


@pytest.mark.parametrize(
    "conteudo,frase",
    [
        (JOBS.encode() + "\r\n1;ç;x;a;;1;2026-11-01;ok\r\n".encode("latin-1"), "UTF-8"),
        ((JOBS + "\r\n1;\"aberta;x;a;;1;2026-11-01;ok\r\n").encode(), "aspas"),
        (("\ufeffjobId;job;outra\r\n1;2;3\r\n").encode(), "primeira linha"),
    ],
)
def test_ca451_defeito_do_conteudo_fecha_a_importacao_com_o_motivo(cliente, csrf, conteudo,
                                                                    frase):
    entrada = _entrada("dbx_jobs.csv", conteudo, cabecalho=JOBS)
    imp = _criar(cliente, csrf, entrada).json()
    r = _enviar(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], 1, conteudo)
    assert r.status_code == 200
    assert r.json()["situacao"] == "falhou" and frase in r.json()["motivo"]
    assert r.json()["situacao_da_importacao"] == "falhou"
    lido = cliente.get(f"{URL}/{imp['id']}").json()
    assert lido["situacao"] == "falhou"
    assert cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf).status_code == 409


def test_ca451_um_arquivo_que_falha_para_os_outros(cliente, csrf):
    ruim = (JOBS + "\r\n1;\"aberta\r\n").encode()
    bom = _jobs(_linha("2"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", ruim),
                 _entrada("dbx_jobs_2.csv", bom)).json()
    _enviar(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], 1, ruim)
    outro = cliente.get(f"{URL}/{imp['id']}").json()["arquivos"][1]
    assert outro["situacao"] == "falhou" and outro["motivo"] == casos.OUTRO_FALHOU
    assert _enviar(cliente, csrf, imp["id"], outro["id"], 1, bom).status_code == 409


def test_linha_com_colunas_de_menos_conta_como_rejeitada(cliente, csrf):
    conteudo = _jobs(_linha("1"), "2;so;tres")
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    resumo = cliente.get(f"{URL}/{imp['id']}").json()["simulacao"]
    arquivo = resumo["por_arquivo"][0]
    assert (arquivo["linhas"], arquivo["rejeitadas"], arquivo["com_leitor"]) == (2, 1, True)
    assert resumo["linhas_rejeitadas"] == 1


SIGNINS = '"appDisplayName";"signInsComSucesso";"signInsComFalha";"percentualSucesso";"periodo"'


DEPENDENCIAS = ('"workspace";"componente";"origem";"tipo";"alvo";"chamadas";"falhas";"primeiro";'
                '"ultimo"')


def _csv(cabecalho: str, *linhas: str) -> bytes:
    return "\r\n".join(["﻿" + cabecalho, *linhas]).encode() + b"\r\n"


def test_ca475_linha_ignorada_conta_a_parte_com_o_motivo_no_resumo_e_no_relatorio(
    cliente, csrf, partes_pequenas
):
    logins = _csv(
        SIGNINS,
        '"Portal Vendas";"10";"1";"90";"últimos 30 dias"',
        '"";"3";"0";"100";"últimos 30 dias"',
        '" ";"4";"0";"100";"últimos 30 dias"',
        '"Portal Vendas";"x";"y";"0";"últimos 30 dias"',
    )
    chamadas = _csv(
        DEPENDENCIAS,
        '"ws";"appi-vendas";"app-vendas";"SQL";"10.20.30.40:1433";"7";"0";"";""',
        '"ws";"appi-vendas";"app-vendas";"SQL";"[2001:db8::1]:443";"2";"0";"";""',
    )
    imp = _criar(cliente, csrf, _entrada("entra_signins_por_aplicacao_30d.csv", logins),
                 _entrada("az_appinsights_dependencias_30d.csv", chamadas)).json()
    for arquivo, conteudo in zip(imp["arquivos"], (logins, chamadas), strict=True):
        _enviar_tudo(cliente, csrf, imp["id"], arquivo["id"], conteudo)
    resumo = cliente.get(f"{URL}/{imp['id']}").json()["simulacao"]
    entra, azure = resumo["por_arquivo"]
    assert (entra["linhas"], entra["rejeitadas"], entra["ignoradas"]) == (4, 1, 2)
    assert entra["ignoradas_por_motivo"] == {"Login sem nome do aplicativo": 2}
    assert (azure["rejeitadas"], azure["ignoradas"]) == (0, 2)
    assert azure["ignoradas_por_motivo"] == {"Destino só com IP": 2}
    assert not any(k.startswith("ignorada") for k in entra["outras"] | azure["outras"])
    assert (resumo["linhas_ignoradas"], resumo["linhas_rejeitadas"]) == (4, 1)
    assert "ignoradas" not in resumo["por_resultado"]

    # Aplicar não muda nada nas fichas e guarda as mesmas contagens.
    aplicada = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf).json()
    assert aplicada["aplicacao"]["linhas_ignoradas"] == 4
    assert aplicada["aplicacao"]["por_grupo"] == {}

    relatorio = cliente.get(f"/api/importacoes-da-varredura/{imp['id']}/relatorio").content
    cabecalho, linha = list(csv.reader(io.StringIO(relatorio.decode("utf-8-sig")),
                                       delimiter=";"))[:2]
    i = cabecalho.index("rejeitadas")
    assert cabecalho[i + 1] == "ignoradas"
    assert (linha[i], linha[i + 1]) == ("1", "2")


# -- o encaixe dos leitores, a área do resultado e o relatório: CA-453 ------------------------


class _LeitorDeTeste:
    tipo = "dbx_jobs"
    grupos = frozenset({"teste"})

    def ler(self, linha):
        if "@" in linha["executaComo"]:
            yield Contagem("pessoa")
        if linha["jobId"] == "com-email":
            yield Achado("teste", "job", Ponta((Identificador("databricks_schema", "a"),)),
                         dados={"quem": "pessoa@empresa.com"})
            return
        yield Achado(
            "teste", f"job:{linha['job']}",
            Ponta((Identificador("databricks_schema", linha["jobId"]),), nome=linha["job"]),
            dados={"execucoes": int(linha["execucoes90d"]), "ultima": linha["ultimaExecucao"]},
        )


class _CasadorDeTeste:
    def __init__(self, ativos):
        self.ativos = ativos

    def casar(self, ponta):
        valor = ponta.identificadores[0].valor
        if valor == "parecido":
            return Casamento(self.ativos["a"], "nome_parecido")
        if valor in self.ativos:
            return Casamento(self.ativos[valor], "identificador")
        return Casamento(None, "sem_correspondencia")


@pytest.fixture
def com_leitor(monkeypatch, cliente, csrf, area):
    ativo = _ativo(cliente, csrf, area)
    monkeypatch.setitem(leitura.LEITORES, "dbx_jobs", _LeitorDeTeste())
    monkeypatch.setattr(casos, "fabricar_casador",
                        lambda _s, _a, _arquivo, _guarda: _CasadorDeTeste({"a": ativo["id"]}))
    aplicados = []

    def aplicador(_sessao, resultados, _usuario):
        lote = list(resultados)
        aplicados.extend(lote)
        return {"gravados": len(lote)}

    monkeypatch.setitem(casos.APLICADORES, "teste", aplicador)
    return ativo, aplicados


def test_todo_grupo_dos_leitores_tem_aplicador():
    for leitor in leitura.LEITORES.values():
        assert leitor.grupos <= casos.APLICADORES.keys(), leitor.tipo


def test_ca453_so_o_casado_fica_guardado_e_o_sem_par_e_so_numero(
    cliente, csrf, sessao, com_leitor, partes_pequenas
):
    ativo, aplicados = com_leitor
    conteudo = _jobs(
        _linha("a", job="carga", execucoes=2, ultima="2026-10-01"),
        _linha("a", job="carga", execucoes=3, ultima="2026-11-02"),
        _linha("job-sem-par-xyz", job="segredo-sem-par-xyz"),
        _linha("parecido", job="quase-xyz"),
        _linha("a", job="outra", quem="pessoa.sem.par@empresa.com"),
        _linha("com-email"),
    )
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    lido = cliente.get(f"{URL}/{imp['id']}").json()
    arquivo = lido["simulacao"]["por_arquivo"][0]
    assert arquivo["com_leitor"] is True
    assert (arquivo["linhas"], arquivo["casadas"], arquivo["sem_correspondencia"],
            arquivo["por_nome_parecido"], arquivo["rejeitadas"]) == (6, 3, 1, 1, 1)
    assert arquivo["outras"] == {"pessoa": 1}
    assert lido["simulacao"]["ativos"] == 1

    area = sessao.scalars(select(ResultadoDaImportacao).where(
        ResultadoDaImportacao.importacao_id == imp["id"])).all()
    por_chave = {r.chave: r.contagens for r in area}
    # A mesma chave em partes diferentes soma; a data fica a mais nova.
    assert por_chave["job:carga"] == {"execucoes": 5, "ultima": "2026-11-02"}
    assert set(por_chave) == {"job:carga", "job:outra"}
    assert {str(r.ativo_id) for r in area} == {ativo["id"]}

    # Nenhum valor da linha sem par, nem o e-mail, em lugar nenhum.
    relatorio = cliente.get(f"/api/importacoes-da-varredura/{imp['id']}/relatorio").content
    registro = sessao.get(ImportacaoDaVarredura, imp["id"])
    arquivos = sessao.scalars(select(ArquivoDaImportacao).where(
        ArquivoDaImportacao.importacao_id == imp["id"])).all()
    guardado = " ".join([
        json.dumps(lido), relatorio.decode("utf-8-sig"), json.dumps(registro.resumo_da_simulacao),
        json.dumps([r.contagens for r in area]), " ".join(r.chave for r in area),
        " ".join(json.dumps(a.contagens) + a.resto.decode() for a in arquivos),
    ])
    for proibido in ("sem-par-xyz", "quase-xyz", "@empresa.com"):
        assert proibido not in guardado

    r = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == "aplicada"
    assert r.json()["aplicacao"]["por_grupo"] == {"teste": {"gravados": 2}}
    assert {x.chave for x in aplicados} == {"job:carga", "job:outra"}
    assert aplicados[0].coletado_em == date(2026, 11, 4)
    assert sessao.scalars(select(ResultadoDaImportacao).where(
        ResultadoDaImportacao.importacao_id == imp["id"])).all() == []


def test_ca453_relatorio_por_arquivo_so_com_numeros(cliente, csrf):
    conteudo = _jobs(_linha("1"), _linha("2"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo),
                 _entrada("dbx_colunas.csv", (COLUNAS + "\r\n").encode())).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    r = cliente.get(f"/api/importacoes-da-varredura/{imp['id']}/relatorio")
    assert r.status_code == 200
    linhas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas[0][:5] == ["arquivo", "fonte", "tipo", "situacao", "linhas"]
    assert linhas[1][:5] == ["dbx_jobs.csv", "databricks", "dbx_jobs", "lido", "2"]
    assert linhas[2][3] == "nao_usado"
    historico = cliente.get("/api/importacoes-da-varredura").json()
    item = next(x for x in historico if x["id"] == imp["id"])
    assert item["tipo"] == "bruta" and item["nome_do_arquivo"] == "dbx_jobs.csv"


def test_ca453_o_aplicador_recebe_o_grupo_inteiro_lido_em_lotes(cliente, csrf, monkeypatch,
                                                               com_leitor):
    _ativo_, aplicados = com_leitor
    monkeypatch.setattr(casos, "LOTE_DA_APLICACAO", 1)
    conteudo = _jobs(_linha("a", job="carga"), _linha("a", job="outra"), _linha("a", job="mais"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    r = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf)
    assert r.json()["aplicacao"]["por_grupo"] == {"teste": {"gravados": 3}}
    assert sorted(x.chave for x in aplicados) == ["job:carga", "job:mais", "job:outra"]


def test_ca453_a_mesma_chave_de_fontes_diferentes_nao_se_soma(cliente, csrf, sessao, com_leitor):
    ativo, _ = com_leitor
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha("1")))).json()
    area = casos.AreaDoResultado(sessao, imp["id"])
    for fonte in ("databricks", "azure", "azure"):
        area.somar(ativo["id"], "teste", "k", {"n": 1}, fonte=fonte, coletado_em=date(2026, 11, 1))
    area.gravar()
    linhas = sessao.scalars(select(ResultadoDaImportacao).where(
        ResultadoDaImportacao.importacao_id == imp["id"])).all()
    assert sorted((x.fonte, x.contagens["n"]) for x in linhas) == [("azure", 2), ("databricks", 1)]


def test_ca453_nome_com_inicio_de_formula_nao_vira_formula_no_relatorio(cliente, csrf):
    arquivos = [_entrada(nome, _jobs(_linha(str(i))))
                for i, nome in enumerate(["=1+1.csv", "+soma.csv", "@x.csv", "- -x.csv"])]
    imp = _criar(cliente, csrf, *arquivos).json()
    for a, entrada in zip(imp["arquivos"], arquivos, strict=True):
        conteudo = _jobs(_linha(str(arquivos.index(entrada))))
        _enviar_tudo(cliente, csrf, imp["id"], a["id"], conteudo)
    r = cliente.get(f"/api/importacoes-da-varredura/{imp['id']}/relatorio")
    linhas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))[1:]
    assert len(linhas) == 4
    for linha in linhas:
        assert linha[0][:1] not in ("=", "+", "-", "@", "\t", "\r"), linha[0]


def test_a5_a_importacao_ativa_nao_toma_o_lugar_da_parada_na_limpeza(cliente, csrf, sessao,
                                                                      monkeypatch,
                                                                      partes_pequenas):
    # Uma só por vez: a mais antiga está ativa (parte nova agora), a outra parou há 25 h.
    monkeypatch.setattr(casos, "PARADAS_POR_VEZ", 1)
    conteudo = _jobs(*[_linha(str(i)) for i in range(4)])
    ativa = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    parada = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    agora = datetime.now(UTC)
    sessao.get(ImportacaoDaVarredura, ativa["id"]).simulada_em = agora - timedelta(hours=30)
    sessao.get(ImportacaoDaVarredura, parada["id"]).simulada_em = agora - timedelta(hours=26)
    sessao.get(ArquivoDaImportacao, parada["arquivos"][0]["id"]).atualizado_em = (
        agora - timedelta(hours=25))
    sessao.flush()
    casos.vencer(sessao)
    sessao.expire_all()
    assert sessao.get(ImportacaoDaVarredura, parada["id"]).situacao == "falhou"
    assert sessao.get(ImportacaoDaVarredura, ativa["id"]).situacao == "recebendo"


def test_a5_a_limpeza_trava_a_importacao_antes_de_apagar_o_resultado(cliente, csrf, sessao,
                                                                      com_leitor):
    # A mesma trava de `aplicar`: a importação sendo aplicada não perde o resultado no meio.
    conteudo = _jobs(_linha("a"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    sessao.get(ImportacaoDaVarredura, imp["id"]).simulada_em = (
        datetime.now(UTC) - timedelta(hours=25))
    sessao.flush()
    comandos = []
    conexao = sessao.connection()
    ouvir = lambda *a: comandos.append(" ".join(a[2].split()).lower())  # noqa: E731
    event.listen(conexao, "before_cursor_execute", ouvir)
    try:
        casos.vencer(sessao)
    finally:
        event.remove(conexao, "before_cursor_execute", ouvir)
    trava = next(i for i, c in enumerate(comandos)
                 if c.startswith("select importacao_da_varredura.id")
                 and "for update skip locked" in c)
    apaga = next(i for i, c in enumerate(comandos) if c.startswith("delete from resultado_da"))
    assert trava < apaga
    assert sessao.scalars(select(ResultadoDaImportacao).where(
        ResultadoDaImportacao.importacao_id == imp["id"])).all() == []


def test_a5_a_limpeza_roda_sozinha_numa_transacao_propria(monkeypatch):
    chamadas = []

    class _Sessao:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            chamadas.append("fechou")

        def commit(self):
            chamadas.append("gravou")

    def vencer(_sessao):
        chamadas.append("venceu")
        if chamadas.count("venceu") == 1:
            raise RuntimeError("banco fora")

    monkeypatch.setattr(casos, "vencer", vencer)

    async def rodar():
        tarefa = asyncio.create_task(limpeza_periodica.limpar_sempre(_Sessao, 0))
        while "gravou" not in chamadas:
            await asyncio.sleep(0.01)
        tarefa.cancel()

    asyncio.run(asyncio.wait_for(rodar(), timeout=5))
    # A primeira volta falhou e não gravou; a segunda roda de novo e grava.
    assert chamadas[:5] == ["venceu", "fechou", "venceu", "gravou", "fechou"]


# -- aplicar --------------------------------------------------------------------------------


def test_aplicar_uma_vez_so_dentro_de_24h_e_nao_pela_rota_antiga(cliente, csrf, sessao):
    conteudo = _jobs(_linha("1"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    iid = imp["id"]
    assert cliente.post(f"{URL}/{iid}/aplicacao", headers=csrf).status_code == 409
    _enviar_tudo(cliente, csrf, iid, imp["arquivos"][0]["id"], conteudo)
    antiga = cliente.post(f"/api/importacoes-da-varredura/{iid}/aplicacao",
                          files={"arquivo": ("x.csv", conteudo, "text/csv")}, headers=csrf)
    assert antiga.status_code in (404, 422)
    assert cliente.get(f"{URL}/{iid}").json()["situacao"] == "simulada"

    registro = sessao.get(ImportacaoDaVarredura, iid)
    simulada_em = registro.simulada_em
    registro.simulada_em = datetime.now(UTC) - timedelta(hours=25)
    sessao.flush()
    r = cliente.post(f"{URL}/{iid}/aplicacao", headers=csrf)
    assert r.status_code == 422 and "24 horas" in r.json()["detalhe"]
    registro.simulada_em = simulada_em
    sessao.flush()

    assert cliente.post(f"{URL}/{iid}/aplicacao", headers=csrf).status_code == 200
    assert cliente.post(f"{URL}/{iid}/aplicacao", headers=csrf).status_code == 409


def test_a1_simulacao_vencida_perde_o_resultado_guardado(cliente, csrf, sessao, com_leitor):
    conteudo = _jobs(_linha("a"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    consulta = select(ResultadoDaImportacao).where(
        ResultadoDaImportacao.importacao_id == imp["id"])
    assert len(sessao.scalars(consulta).all()) == 1
    sessao.get(ImportacaoDaVarredura, imp["id"]).simulada_em = (
        datetime.now(UTC) - timedelta(hours=25))
    sessao.flush()
    cliente.get(f"{URL}/{imp['id']}")
    assert sessao.scalars(consulta).all() == []


# -- permissão: CA-455 ----------------------------------------------------------------------


@pytest.mark.parametrize("papel", ["comum", None])
def test_ca455_so_quem_importa_varredura(cliente, sessao, papel):
    cabecalhos = apoio.entra_com_papel(cliente, sessao, papel)
    jobs = _jobs(_linha("1"))
    assert _criar(cliente, cabecalhos, _entrada("dbx_jobs.csv", jobs)).status_code == 403
    iid = "00000000-0000-0000-0000-000000000001"
    assert cliente.get(f"{URL}/{iid}").status_code == 403
    assert _enviar(cliente, cabecalhos, iid, iid, 1, jobs).status_code == 403
    assert cliente.post(f"{URL}/{iid}/aplicacao", headers=cabecalhos).status_code == 403


def test_ca455_sem_sessao_e_401(cliente):
    iid = "00000000-0000-0000-0000-000000000001"
    assert cliente.get(f"{URL}/{iid}").status_code == 401
    assert cliente.put(f"{URL}/{iid}/arquivos/{iid}/partes/1", content=b"x").status_code == 401


def test_ca455_parte_de_importacao_de_outra_pessoa_e_403(cliente, csrf, sessao):
    jobs = _jobs(_linha("1"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    outra = apoio.entra_com_papel(cliente, sessao, "superusuario")
    r = _enviar(cliente, outra, imp["id"], imp["arquivos"][0]["id"], 1, jobs)
    assert r.status_code == 403
    assert r.json()["detalhe"] == casos.SO_QUEM_CRIOU
    # Consultar, quem importa consulta.
    assert cliente.get(f"{URL}/{imp['id']}").status_code == 200


def test_ca455_criar_e_aplicar_sem_token_anti_csrf_sao_recusados(cliente, csrf):
    jobs = _jobs(_linha("1"))
    assert _criar(cliente, {}, _entrada("dbx_jobs.csv", jobs)).status_code == 403
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], jobs)
    assert cliente.post(f"{URL}/{imp['id']}/aplicacao").status_code == 403


def test_ca455_outra_pessoa_que_importa_aplica(cliente, csrf, sessao):
    jobs = _jobs(_linha("1"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], jobs)
    outra = apoio.entra_com_papel(cliente, sessao, "superusuario")
    assert cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=outra).status_code == 200


def test_arquivo_de_outra_importacao_e_404(cliente, csrf):
    jobs = _jobs(_linha("1"))
    a = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    b = _criar(cliente, csrf, _entrada("dbx_jobs.csv", jobs)).json()
    r = _enviar(cliente, csrf, a["id"], b["arquivos"][0]["id"], 1, jobs)
    assert r.status_code == 404


# -- o casador e o aplicador da sugestão de identificador, ligados (CA-456) ------------------


def test_ca456_o_casador_real_casa_pelo_identificador_e_so_sugere_pelo_nome(
    cliente, csrf, area, sessao, monkeypatch
):
    """Com o casamento de verdade: o identificador igual guarda o dado; o nome parecido, só a
    sugestão de identificador, gravada ao aplicar."""
    s = apoio.sufixo()
    monkeypatch.setitem(leitura.LEITORES, "dbx_jobs", _LeitorDeTeste())
    monkeypatch.setitem(casos.APLICADORES, "teste", lambda _s, r, _u: {"gravados": len(list(r))})
    parecido, dono = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    sessao.get(Ativo, parecido["id"]).nome = f"Quokka {s} Carga"
    sessao.add(AtivoIdentificador(ativo_id=dono["id"], tipo="databricks_schema",
                                  valor=f"cat.sch_{s}", valor_normalizado=f"cat.sch_{s}"))
    sessao.flush()
    conteudo = _jobs(_linha(f"cat.sch_{s}", job="outro nome"),
                     _linha(f"novo.sch_{s}", job=f"Quokka {s} Carga"))
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", conteudo)).json()
    _enviar_tudo(cliente, csrf, imp["id"], imp["arquivos"][0]["id"], conteudo)
    arquivo = cliente.get(f"{URL}/{imp['id']}").json()["simulacao"]["por_arquivo"][0]
    assert (arquivo["casadas"], arquivo["por_nome_parecido"]) == (1, 1)
    guardado = {(str(r.ativo_id), r.grupo) for r in sessao.scalars(select(
        ResultadoDaImportacao).where(ResultadoDaImportacao.importacao_id == imp["id"]))}
    assert guardado == {(dono["id"], "teste"), (parecido["id"], "sugestao_de_identificador")}
    assert sessao.scalar(select(SugestaoDeIdentificador).where(
        SugestaoDeIdentificador.ativo_id == parecido["id"])) is None

    r = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["aplicacao"]["por_grupo"] == {
        "teste": {"gravados": 1}, "sugestao_de_identificador": {"sugerida": 1}}
    [sugestao] = sessao.scalars(select(SugestaoDeIdentificador).where(
        SugestaoDeIdentificador.ativo_id == parecido["id"]))
    assert (sugestao.tipo, sugestao.valor, sugestao.fonte, sugestao.coletado_em) == (
        "databricks_schema", f"novo.sch_{s}", "databricks", date(2026, 11, 4))
    assert sugestao.nome_na_varredura == f"Quokka {s} Carga"
