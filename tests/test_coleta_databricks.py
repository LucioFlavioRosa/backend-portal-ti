"""Coleta bruta do Databricks de ponta a ponta (etapa 2, CA-459 a CA-462): enviar, aplicar, ficha.

Arquivos sintéticos com o cabeçalho dos reais, enviados pela importação em partes (1A) e casados
pelo identificador técnico (1B). Os valores pessoais são inventados: provam que nada deles chega
ao banco, ao resumo ou ao relatório.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import (
    AtivoIdentificador,
    Dependencia,
    DetalheDaVarredura,
    ImportacaoDaVarredura,
    UsoPorFonte,
)
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.dominio.identificadores import normalizar
from tests import apoio_de_ativos as apoio
from tests.test_importacao_bruta import URL, _criar, _entrada, _enviar_tudo
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

__all__ = ["_cache_limpo", "area", "cliente", "csrf", "sessao"]

APP = "7f257308-e006-4eaf-8fc6-f40b40cfb18c"
PESSOA = "fulana.silva@empresa.com.br"
OUTRA = "beltrano@empresa.com.br"
CAMINHO = "abfss://raw@contaprd.dfs.core.windows.net/landing/arquivo.parquet"
PROIBIDOS = (PESSOA, OUTRA, "@empresa.com", "abfss://", "contaprd", "landing/arquivo")

CABECALHOS = {
    "dbx_tabelas": "catalogo;schema;tabela;nomeCompleto;tipo;formato;owner;comentario;"
    "storageLocation;criadoEm;criadoPor;atualizadoEm;atualizadoPor",
    "dbx_jobs": "jobId;job;descricao;executaComo;tags;execucoes90d;ultimaExecucao;ultimoResultado",
    "dbx_pipelines": "pipelineId;pipeline;tipo;criadoPor;executaComo;tags;atualizadoEm",
    "dbx_uso_tabelas_90d": "tabela;catalogo;schema;usuario;acao;qtdAcessos;diasComAcesso;"
    "primeiroAcesso;ultimoAcesso",
    "dbx_linhagem_tabelas_90d": "origem;origemCatalogo;origemTipo;origemCaminho;destino;"
    "destinoCatalogo;destinoTipo;tipoEntidade;entityId;qtdEventos;qtdUsuarios;ultimoUsuario;"
    "ultimoEvento",
}


def _arquivo(tipo: str, *linhas: str) -> bytes:
    return ("\r\n".join(["﻿" + CABECALHOS[tipo], *linhas]) + "\r\n").encode("utf-8")


def _tabela(nome: str, atualizado="2026-10-03T10:00:00Z") -> str:
    cat, sch, tab = nome.split(".")
    return (
        f"{cat};{sch};{tab};{nome};MANAGED;DELTA;{PESSOA};tabela do {OUTRA};{CAMINHO};"
        f"2025-01-01T00:00:00Z;{PESSOA};{atualizado};{OUTRA}"
    )


def _uso(nome: str, usuario: str, acao: str, acessos: int) -> str:
    cat, sch, _ = nome.split(".")
    return (
        f"{nome};{cat};{sch};{usuario};{acao};{acessos};3;2026-09-01T08:00:00Z;2026-11-01T08:00:00Z"
    )


def _linhagem(origem: str, destino: str, job="101", eventos=7) -> str:
    cat_o = origem.split(".")[0] if origem else ""
    tipo_o = "TABLE" if origem else "PATH"
    return (
        f"{origem};{cat_o};{tipo_o};{CAMINHO};{destino};{destino.split('.')[0]};TABLE;JOB;{job};"
        f"{eventos};2;{PESSOA};2026-11-02T03:00:00Z"
    )


def _job(ident: str, nome: str, quem: str, execucoes=30) -> str:
    return (
        f"{ident};{nome};falar com {OUTRA};{quem};dono={PESSOA};{execucoes};"
        "2026-11-03T01:00:00Z;SUCCESS"
    )


def _coleta() -> dict[str, bytes]:
    """Vendas lê de fora e escreve; o job 101 leva pedidos (Vendas) à razão (Financeiro)."""
    return {
        "dbx_tabelas": _arquivo(
            "dbx_tabelas",
            _tabela("cat.vendas.pedidos"),
            _tabela("cat.vendas.clientes"),
            _tabela("cat.fin.razao"),
            _tabela("cat.sem_ativo.segredo"),
        ),
        "dbx_uso_tabelas_90d": _arquivo(
            "dbx_uso_tabelas_90d",
            _uso("cat.vendas.pedidos", PESSOA, "getTable", 10),
            _uso("cat.vendas.pedidos", OUTRA, "getTable", 2),
            _uso("cat.vendas.pedidos", APP, "SELECT", 4),
        ),
        "dbx_linhagem_tabelas_90d": _arquivo(
            "dbx_linhagem_tabelas_90d",
            _linhagem("cat.vendas.pedidos", "cat.fin.razao"),
            _linhagem("", "cat.vendas.pedidos", job="303", eventos=3),
            _linhagem("cat.sem_ativo.segredo", "cat.fin.razao", eventos=1),
        ),
        "dbx_jobs": _arquivo(
            "dbx_jobs",
            _job("101", "carga silver", APP),
            _job("202", "job da pessoa", PESSOA),
        ),
        "dbx_pipelines": _arquivo("dbx_pipelines"),
    }


def _identificador(sessao, ativo_id, tipo, valor):
    sessao.add(
        AtivoIdentificador(
            ativo_id=ativo_id, tipo=tipo, valor=valor, valor_normalizado=normalizar(valor)
        )
    )
    sessao.flush()


@pytest.fixture
def ativos(cliente, csrf, area, sessao):
    vendas = _ativo(cliente, csrf, area, nome="Vendas Databricks Teste")
    fin = _ativo(cliente, csrf, area, nome="Financeiro Databricks Teste")
    app = _ativo(cliente, csrf, area, nome="Integrador Databricks Teste")
    _identificador(sessao, vendas["id"], "databricks_schema", "cat.vendas")
    _identificador(sessao, fin["id"], "databricks_schema", "cat.fin")
    _identificador(sessao, app["id"], "entra_app_id", APP)
    return vendas, fin, app


def _importar(cliente, csrf, arquivos: dict[str, bytes], coletado_em="2026-11-04") -> dict:
    entradas = [_entrada(f"{nome}.csv", conteudo) for nome, conteudo in arquivos.items()]
    imp = _criar(cliente, csrf, *entradas, coletado_em=coletado_em).json()
    for a in imp["arquivos"]:
        if a["usado"]:
            nome = a["nome"].removesuffix(".csv")
            _enviar_tudo(cliente, csrf, imp["id"], a["id"], arquivos[nome])
    r = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def _detalhes(sessao, ativo_id) -> dict[tuple[str, str], DetalheDaVarredura]:
    linhas = sessao.scalars(
        select(DetalheDaVarredura).where(
            DetalheDaVarredura.ativo_id == ativo_id, DetalheDaVarredura.fonte == "databricks"
        )
    ).all()
    return {(d.objeto, d.nome): d for d in linhas}


def test_ca459_objetos_com_sentido_e_nada_pessoal(cliente, csrf, sessao, ativos):
    vendas, fin, app = ativos
    aplicada = _importar(cliente, csrf, _coleta())
    assert aplicada["situacao"] == "aplicada"

    v = _detalhes(sessao, vendas["id"])
    pedidos = v[("tabela", "cat.vendas.pedidos")]
    # Leitura pela linhagem (origem); escrita pela linhagem (destino do arquivo).
    assert pedidos.sentido == "leitura_e_escrita"
    assert (pedidos.acessos_90d, pedidos.pessoas_90d, pedidos.servicos_90d) == (16, 2, 1)
    assert pedidos.ligacao == "Vendas Databricks Teste → Databricks"
    assert pedidos.outro_id is None
    assert v[("tabela", "cat.vendas.clientes")].sentido is None
    assert ("schema", "cat.vendas") in v
    job = v[("job", "carga silver")]
    assert (job.sentido, job.execucoes_90d, job.ultimo_resultado) == (
        "leitura",
        30,
        "SUCCESS",
    )
    assert _detalhes(sessao, fin["id"])[("tabela", "cat.fin.razao")].sentido == "escrita"
    assert ("job", "carga silver") in _detalhes(sessao, app["id"])

    detalhes = aplicada["aplicacao"]["por_grupo"]["detalhe_databricks"]
    assert detalhes["detalhes_gravado"] == 3
    assert detalhes["ligacoes_sem_o_ativo_databricks"] == 3

    # Nenhum dado pessoal nem caminho de storage no banco, no resumo ou no relatório.
    todos = sessao.scalars(
        select(DetalheDaVarredura).where(DetalheDaVarredura.fonte == "databricks")
    ).all()
    guardado = " ".join(
        [
            json.dumps(aplicada),
            cliente.get(f"/api/importacoes-da-varredura/{aplicada['id']}/relatorio").text,
            json.dumps(sessao.get(ImportacaoDaVarredura, aplicada["id"]).resumo_da_simulacao),
            " ".join(f"{d.nome} {d.detalhe} {d.ligacao}" for d in todos),
            " ".join(
                str(d.varredura_evidencia)
                for d in sessao.scalars(select(Dependencia).where(Dependencia.a_confirmar)).all()
            ),
        ]
    )
    for proibido in (*PROIBIDOS, "segredo", "job da pessoa"):
        assert proibido not in guardado


def test_p145_com_a_plataforma_marcada_os_detalhes_apontam_para_ela(
    cliente, csrf, sessao, area, ativos
):
    vendas, _, _ = ativos
    plataforma = _ativo(cliente, csrf, area, nome="Databricks")
    _identificador(sessao, plataforma["id"], "plataforma_da_varredura", "databricks")
    aplicada = _importar(cliente, csrf, _coleta())
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    assert str(pedidos.outro_id) == plataforma["id"]
    assert pedidos.ligacao == "Vendas Databricks Teste → Databricks"
    assert (
        "ligacoes_sem_o_ativo_databricks"
        not in (aplicada["aplicacao"]["por_grupo"]["detalhe_databricks"])
    )


def test_ca460_linhagem_entre_dois_ativos_vira_dependencia_a_confirmar(
    cliente, csrf, sessao, ativos
):
    vendas, fin, _ = ativos
    aplicada = _importar(cliente, csrf, _coleta())
    deps = sessao.scalars(
        select(Dependencia).where(
            Dependencia.origem_id == vendas["id"], Dependencia.tipo == "dados"
        )
    ).all()
    assert len(deps) == 1
    d = deps[0]
    assert str(d.destino_id) == fin["id"]
    assert d.a_confirmar and d.fonte == "varredura:databricks"
    assert d.varredura_em == date(2026, 11, 4)
    assert d.varredura_evidencia == "2 tabelas, 7 eventos em 90 dias"
    assert aplicada["aplicacao"]["por_grupo"]["ligacao_databricks"] == {"ligacoes_sugerida": 1}
    # A ponta sem ativo (cat.sem_ativo) não liga nada.
    assert sessao.scalars(
        select(Dependencia).where(Dependencia.destino_id == fin["id"], Dependencia.a_confirmar)
    ).all() == [d]


def test_ca460_dependencia_descartada_nao_volta(cliente, csrf, sessao, ativos):
    vendas, fin, _ = ativos
    chave = sv.DependenciaSugerida(
        tipo="dados", origem_id=vendas["id"], destino_id=fin["id"]
    ).chave()
    quem = apoio.usuario_com_papel(sessao, "superusuario")
    sv.registrar_descarte(
        sessao, vendas["id"], sv.ALVO_DEPENDENCIA, chave, "varredura:databricks", quem.id
    )
    aplicada = _importar(cliente, csrf, _coleta())
    assert aplicada["aplicacao"]["por_grupo"]["ligacao_databricks"] == {"ligacoes_ja_descartada": 1}
    assert (
        sessao.scalars(select(Dependencia).where(Dependencia.origem_id == vendas["id"])).all() == []
    )


def test_ca461_uso_em_90_dias_da_fonte_databricks(cliente, csrf, sessao, ativos):
    vendas, fin, app = ativos
    _importar(cliente, csrf, _coleta())
    for ativo in (vendas, fin, app):
        uso = sessao.get(UsoPorFonte, (ativo["id"], "databricks"))
        assert uso is not None and uso.com_atividade_90d, ativo["nome"]
        assert uso.coletado_em == date(2026, 11, 4)
    ficha = cliente.get(f"/api/ativos/{vendas['id']}").json()
    assert "databricks" in json.dumps(ficha["uso_90d"])


def test_ca462_coleta_nova_substitui_e_a_mais_velha_nao_muda(cliente, csrf, sessao, ativos):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    so_clientes = {"dbx_tabelas": _arquivo("dbx_tabelas", _tabela("cat.vendas.clientes"))}
    nova = _importar(cliente, csrf, so_clientes, coletado_em="2026-11-10")
    assert nova["aplicacao"]["por_grupo"]["detalhe_databricks"]["detalhes_gravado"] == 1
    v = _detalhes(sessao, vendas["id"])
    assert set(v) == {("schema", "cat.vendas"), ("tabela", "cat.vendas.clientes")}
    assert {d.coletado_em for d in v.values()} == {date(2026, 11, 10)}

    velha = _importar(cliente, csrf, _coleta(), coletado_em="2026-11-01")
    assert velha["aplicacao"]["por_grupo"]["detalhe_databricks"].get("detalhes_gravado") is None
    assert set(_detalhes(sessao, vendas["id"])) == set(v)
    # A coleta mais velha não sugere ligação nova nem mexe no uso.
    assert velha["aplicacao"]["por_grupo"]["ligacao_databricks"] == {
        "ligacoes_coleta_mais_antiga": 1
    }
    assert sessao.get(UsoPorFonte, (vendas["id"], "databricks")).coletado_em == date(2026, 11, 10)


def test_ca461_aplicativo_sem_schema_e_sem_atividade_nao_ganha_uso(cliente, csrf, sessao, ativos):
    _, _, app = ativos
    parado = {"dbx_jobs": _arquivo("dbx_jobs", _job("101", "carga silver", APP, execucoes=0))}
    _importar(cliente, csrf, parado)
    assert sessao.get(UsoPorFonte, (app["id"], "databricks")) is None
