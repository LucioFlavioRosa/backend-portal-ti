"""Detalhes da varredura (D1): importação e leitura (cenários 1 a 12), com dados sintéticos.

O arquivo real da primeira carga traz nomes internos e fica fora do repositório público: ele é
conferido à parte, na pilha de e2e (PLANO-DE-TESTES §3.10).
"""

# ruff: noqa: F401, F811, E501

import csv
import io

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import AtivoEvento, DetalheDaVarredura
from app.casos_de_uso.importar_detalhes_da_varredura import (
    ArquivoInvalido,
    importar,
    ler_csv,
    relatorio_em_csv,
)
from app.dominio.detalhes_da_varredura import MAX_LINHAS
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

CABECALHO = (
    "ativo;outro;ligacao;objeto;schema;nome;ambiente;atualizado_ou_executado_em;execucoes_90d;"
    "ultimo_resultado;acessos_90d;pessoas_90d;servicos_90d;detalhe;fonte;coletado_em"
)


def _linhas_do_sistema(sistema, plataforma, coleta="2026-11-04", rotulo=None):
    """Na forma do 4MDG: 2 catálogos, 2 schemas, 15 + 4 tabelas."""
    s, p = sistema["codigo"], plataforma["codigo"]
    lig = rotulo or f"{sistema['nome']} → Plataforma"
    linhas = [
        f"{s};{p};{lig};catalogo;;bronze;prd;;;;;;;1 schema(s) deste sistema;databricks;{coleta}",
        f"{s};{p};{lig};catalogo;;silver;prd;;;;;;;1 schema(s) deste sistema;databricks;{coleta}",
        f"{s};{p};{lig};schema;bronze.x;bronze.x;prd;2026-10-03;;;;;;15 tabela(s)/view(s);databricks;{coleta}",
        f"{s};{p};{lig};schema;silver.x;silver.x;prd;2026-11-04;;;;;;4 tabela(s)/view(s);databricks;{coleta}",
    ]
    linhas += [
        f"{s};{p};{lig};tabela;bronze.x;bronze.x.t{i:02d};prd;2026-10-03;;;{i * 10};2;0;MANAGED · DELTA;databricks;{coleta}"
        for i in range(1, 16)
    ]
    linhas += [
        f"{s};{p};{lig};tabela;silver.x;silver.x.s{i};prd;2026-11-04;;;{i};1;0;MANAGED · DELTA · dado pessoal (tag pii);databricks;{coleta}"
        for i in range(1, 5)
    ]
    return linhas


def _csv(*linhas):
    return ("\n".join([CABECALHO, *linhas]) + "\n").encode("utf-8-sig")


def _rodar(sessao, *linhas, aplicar=True):
    return importar(sessao, ler_csv(_csv(*linhas)), aplicar=aplicar)


def _por_ativo(r):
    return {a.ativo: (str(a.resultado), a.motivo) for a in r.ativos}


def _gravados(sessao, ativo_id=None):
    consulta = select(func.count()).select_from(DetalheDaVarredura)
    if ativo_id:
        consulta = consulta.where(DetalheDaVarredura.ativo_id == ativo_id)
    return sessao.scalar(consulta)


@pytest.fixture
def pontas(cliente, csrf, area):
    plataforma = _ativo(cliente, csrf, area, nome=f"Plataforma {apoio.sufixo()}")
    sistema = _ativo(cliente, csrf, area)
    return sistema, plataforma


# -- importação --------------------------------------------------------------------------


def test_cabecalho_errado_ou_arquivo_grande_recusa_tudo():
    with pytest.raises(ArquivoInvalido, match="cabeçalho"):
        ler_csv("ativo;nome\nx;y\n".encode("utf-8-sig"))
    linha = "x;;lig;tabela;;n;prd;;;;;;;;databricks;2026-11-04"
    with pytest.raises(ArquivoInvalido, match=str(MAX_LINHAS)):
        ler_csv(_csv(*([linha] * (MAX_LINHAS + 1))))


def test_simular_nao_grava_e_preve(pontas, sessao):
    """Cenário 1."""
    sistema, plataforma = pontas
    r = _rodar(sessao, *_linhas_do_sistema(sistema, plataforma), aplicar=False)
    assert _por_ativo(r) == {sistema["codigo"]: ("gravado", "")}
    assert _gravados(sessao) == 0


def test_aplicar_duas_vezes_da_igual(pontas, sessao):
    """Cenário 2."""
    sistema, plataforma = pontas
    linhas = _linhas_do_sistema(sistema, plataforma)
    _rodar(sessao, *linhas)
    eventos = sessao.scalar(select(func.count()).select_from(AtivoEvento))
    r = _rodar(sessao, *linhas)
    assert _por_ativo(r) == {sistema["codigo"]: ("igual", "")}
    assert _gravados(sessao, sistema["id"]) == 23
    assert sessao.scalar(select(func.count()).select_from(AtivoEvento)) == eventos


def test_coleta_nova_substitui_a_anterior_inteira(pontas, sessao):
    """Cenário 3."""
    sistema, plataforma = pontas
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    nova = [
        x.replace("2026-11-04", "2026-11-20")
        for x in _linhas_do_sistema(sistema, plataforma)
        if ".t01;" not in x
    ]
    r = _rodar(sessao, *nova)
    assert _por_ativo(r) == {sistema["codigo"]: ("gravado", "")}
    nomes = set(
        sessao.scalars(
            select(DetalheDaVarredura.nome).where(DetalheDaVarredura.ativo_id == sistema["id"])
        )
    )
    assert "bronze.x.t01" not in nomes, "nada da coleta anterior sobra"
    datas = set(
        sessao.scalars(
            select(DetalheDaVarredura.coletado_em).where(
                DetalheDaVarredura.ativo_id == sistema["id"]
            )
        )
    )
    assert {d.isoformat() for d in datas} == {"2026-11-20"}
    textos = sessao.scalars(
        select(AtivoEvento.texto).where(
            AtivoEvento.ativo_id == sistema["id"], AtivoEvento.tipo == "detalhes_da_varredura"
        )
    ).all()
    assert (
        "Detalhes do Databricks atualizados (coleta de 20/11/2026: 2 schemas, 18 tabelas)" in textos
    )


def test_coleta_mais_antiga_e_ignorada(pontas, sessao):
    """Cenário 4."""
    sistema, plataforma = pontas
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    antiga = [
        x.replace("2026-11-04", "2026-11-01") for x in _linhas_do_sistema(sistema, plataforma)
    ][:3]
    r = _rodar(sessao, *antiga)
    [(resultado, motivo)] = _por_ativo(r).values()
    assert resultado == "ignorado_mais_antigo" and "04/11/2026" in motivo
    assert _gravados(sessao, sistema["id"]) == 23


def test_email_no_detalhe_rejeita_so_a_linha(pontas, sessao):
    """Cenário 5."""
    sistema, plataforma = pontas
    linhas = _linhas_do_sistema(sistema, plataforma)
    linhas[5] = linhas[5].replace("MANAGED · DELTA", "dono fulano@empresa.com.br")
    r = _rodar(sessao, *linhas)
    assert _por_ativo(r)[sistema["codigo"]][0] == "gravado"
    assert [x.numero for x in r.rejeitadas] == [7]
    assert "e-mail" in r.rejeitadas[0].motivo
    assert _gravados(sessao, sistema["id"]) == 22
    assert "fulano" not in relatorio_em_csv(r).decode("utf-8-sig")


def test_ativo_inexistente_rejeita_a_linha(pontas, sessao):
    """Cenário 6."""
    sistema, plataforma = pontas
    r = _rodar(
        sessao,
        f"nao-existe;{plataforma['codigo']};X → Plataforma;schema;a.b;a.b;prd;;;;;;;;databricks;2026-11-04",
        *_linhas_do_sistema(sistema, plataforma)[:4],
    )
    assert [x.numero for x in r.rejeitadas] == [2]
    assert "não encontrado" in r.rejeitadas[0].motivo
    assert _por_ativo(r)[sistema["codigo"]][0] == "gravado"


def test_duas_datas_para_o_mesmo_ativo_rejeitam_o_ativo(pontas, sessao):
    sistema, plataforma = pontas
    linhas = _linhas_do_sistema(sistema, plataforma)
    linhas[-1] = linhas[-1].replace("2026-11-04", "2026-11-05")
    r = _rodar(sessao, *linhas)
    [(resultado, motivo)] = _por_ativo(r).values()
    assert resultado == "rejeitado" and "Duas datas" in motivo
    assert _gravados(sessao, sistema["id"]) == 0


def test_objeto_repetido_fica_a_primeira_linha(pontas, sessao):
    """P68: o banco guarda um objeto por nome na ligação."""
    sistema, plataforma = pontas
    linhas = _linhas_do_sistema(sistema, plataforma)[:4]
    linhas.append(linhas[3])
    r = _rodar(sessao, *linhas)
    assert [x.numero for x in r.rejeitadas] == [6]
    assert _gravados(sessao, sistema["id"]) == 4


# -- leitura -----------------------------------------------------------------------------


def _resumo(cliente, ativo_id):
    r = cliente.get(f"/api/ativos/{ativo_id}/detalhes-da-varredura?fonte=databricks")
    assert r.status_code == 200, r.text
    return r.json()


def test_resumo_do_sistema(cliente, pontas, sessao):
    """Cenário 7."""
    sistema, plataforma = pontas
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    r = _resumo(cliente, sistema["id"])
    [lig] = r["ligacoes"]
    assert r["coletado_em"] == "2026-11-04"
    assert lig["outro"]["id"] == plataforma["id"]
    assert (
        lig["contagens"]["catalogo"],
        lig["contagens"]["schema"],
        lig["contagens"]["tabela"],
    ) == (2, 2, 19)
    ficha = cliente.get(f"/api/ativos/{sistema['id']}").json()
    assert ficha["detalhes_da_varredura"]["databricks"] == {
        "coletado_em": "2026-11-04",
        "ligacoes": 1,
        "objetos": 23,
    }


def test_resumo_da_plataforma_traz_as_ligacoes_em_que_ela_e_ponta(
    cliente, csrf, area, pontas, sessao
):
    """Cenário 8: no Databricks aparecem todas as ligações (29 no arquivo real)."""
    sistema, plataforma = pontas
    outro = _ativo(cliente, csrf, area)
    _rodar(
        sessao,
        *_linhas_do_sistema(sistema, plataforma),
        *_linhas_do_sistema(outro, plataforma, rotulo=f"{outro['nome']} → Plataforma"),
    )
    r = _resumo(cliente, plataforma["id"])
    assert sorted(x["outro"]["id"] for x in r["ligacoes"]) == sorted([sistema["id"], outro["id"]])
    assert (
        cliente.get(f"/api/ativos/{plataforma['id']}").json()["detalhes_da_varredura"][
            "databricks"
        ]["ligacoes"]
        == 2
    )


def test_objetos_do_schema_pela_ordem_de_acessos(cliente, pontas, sessao):
    """Cenário 9."""
    sistema, plataforma = pontas
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    r = cliente.get(
        f"/api/ativos/{sistema['id']}/detalhes-da-varredura/objetos",
        params={
            "fonte": "databricks",
            "schema": "bronze.x",
            "objeto": "tabela",
            "ordem": "acessos",
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["total"], corpo["pagina"], len(corpo["itens"])) == (15, 1, 15)
    acessos = [x["acessos_90d"] for x in corpo["itens"]]
    assert acessos == sorted(acessos, reverse=True)
    silver = cliente.get(
        f"/api/ativos/{sistema['id']}/detalhes-da-varredura/objetos",
        params={"schema": "silver.x", "objeto": "tabela"},
    ).json()["itens"]
    assert all(x["dado_pessoal"] for x in silver)


def test_busca_sem_acento_ambiente_e_pagina(cliente, pontas, sessao):
    sistema, plataforma = pontas
    s, p = sistema["codigo"], plataforma["codigo"]
    lig = f"{sistema['nome']} → Plataforma"
    linhas = [
        f"{s};{p};{lig};tabela;a.b;a.b.Situação_{i:03d};prd;;;;;;;;databricks;2026-11-04"
        for i in range(120)
    ]
    linhas += [
        f"{s};{p};{lig};tabela;a.b;a.b.qas_{i};qas;;;;;;;;databricks;2026-11-04" for i in range(3)
    ]
    linhas.append(f"{s};{p};{lig};job;;job noturno;;2026-11-04;30;FAILED;;;;;databricks;2026-11-04")
    _rodar(sessao, *linhas)
    url = f"/api/ativos/{sistema['id']}/detalhes-da-varredura/objetos"
    pagina1 = cliente.get(url, params={"q": "SITUACAO"}).json()
    assert (pagina1["total"], len(pagina1["itens"])) == (120, 100)
    assert len(cliente.get(url, params={"q": "situacao", "pagina": 2}).json()["itens"]) == 20
    so_prd = cliente.get(url, params={"ambiente": "prd"}).json()
    assert so_prd["total"] == 121, "o job, sem ambiente, não some com o filtro (P71)"
    assert cliente.get(url, params={"ambiente": ["prd", "qas"]}).json()["total"] == 124
    assert cliente.get(url, params={"ordem": "acaso"}).status_code == 422
    assert cliente.get(url, params={"objeto": "funcao"}).status_code == 422


def test_schema_aberto_pede_so_tabelas_e_views(cliente, pontas, sessao):
    """Revisão do front: o próprio schema e o volume não entram na lista do schema."""
    sistema, plataforma = pontas
    s, p = sistema["codigo"], plataforma["codigo"]
    lig = f"{sistema['nome']} → Plataforma"
    _rodar(
        sessao,
        f"{s};{p};{lig};schema;a.b;a.b;prd;;;;;;;;databricks;2026-11-04",
        f"{s};{p};{lig};tabela;a.b;a.b.t;prd;;;;;;;;databricks;2026-11-04",
        f"{s};{p};{lig};view;a.b;a.b.v;prd;;;;;;;;databricks;2026-11-04",
        f"{s};{p};{lig};volume;a.b;a.b.vol;prd;;;;;;;EXTERNAL · storage x/y;databricks;2026-11-04",
    )
    r = cliente.get(
        f"/api/ativos/{sistema['id']}/detalhes-da-varredura/objetos",
        params={"schema": "a.b", "objeto": ["tabela", "view"]},
    ).json()
    assert (r["total"], sorted(x["nome"] for x in r["itens"])) == (2, ["a.b.t", "a.b.v"])


def test_csv_dos_objetos_com_os_mesmos_filtros(cliente, pontas, sessao):
    sistema, plataforma = pontas
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    r = cliente.get(
        f"/api/ativos/{sistema['id']}/detalhes-da-varredura/objetos.csv",
        params={"schema": "bronze.x", "objeto": "tabela"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    linhas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas[0][:4] == ["ligacao", "objeto", "schema_pai", "nome"]
    assert len(linhas) == 16


def test_ativo_sem_detalhes(cliente, pontas):
    """Cenário 10."""
    sistema, _ = pontas
    assert cliente.get(f"/api/ativos/{sistema['id']}").json()["detalhes_da_varredura"] is None
    assert _resumo(cliente, sistema["id"]) == {"coletado_em": None, "ligacoes": []}


def test_sem_le_inventario_e_403(cliente, pontas, sessao):
    """Cenário 11."""
    sistema, _ = pontas
    apoio.entra(cliente, apoio.usuario_com_papel(sessao, None))
    for sufixo in ("", "/objetos", "/objetos.csv"):
        assert (
            cliente.get(f"/api/ativos/{sistema['id']}/detalhes-da-varredura{sufixo}").status_code
            == 403
        )


def test_detalhes_nao_mexem_no_selo_nem_na_completude(cliente, csrf, pontas, sessao):
    """Cenário 12."""
    sistema, plataforma = pontas
    apoio.deixar_aprovavel(cliente, sistema["id"], sessao)
    assert cliente.post(f"/api/ativos/{sistema['id']}/selo", headers=csrf).status_code == 200
    antes = cliente.get(f"/api/ativos/{sistema['id']}").json()
    _rodar(sessao, *_linhas_do_sistema(sistema, plataforma))
    depois = cliente.get(f"/api/ativos/{sistema['id']}").json()
    assert depois["selo"]["estado"] == "aprovado"
    assert (depois["completude"], depois["pendencias"], depois["divergencias"]) == (
        antes["completude"],
        antes["pendencias"],
        antes["divergencias"],
    )


def test_comando_sem_arquivo_sai_com_2(tmp_path):
    from app.comandos.importar_detalhes_da_varredura import main

    assert main(["--arquivo", str(tmp_path / "nao-existe.csv")]) == 2


# -- revisão do Codex --------------------------------------------------------------------


def test_duas_datas_mesmo_com_objeto_repetido_rejeitam_o_ativo(pontas, sessao):
    sistema, plataforma = pontas
    linhas = _linhas_do_sistema(sistema, plataforma)[:4]
    linhas.append(linhas[3].replace("2026-11-04", "2026-11-05"))
    r = _rodar(sessao, *linhas)
    [(resultado, _)] = _por_ativo(r).values()
    assert resultado == "rejeitado"
    assert _gravados(sessao, sistema["id"]) == 0


def test_relatorio_nao_repete_o_que_a_linha_trouxe(pontas, sessao):
    sistema, plataforma = pontas
    r = _rodar(
        sessao,
        f"{sistema['codigo']};fulano@empresa.com.br;X → Y;schema;a.b;a.b;prd;;;;;;;;databricks;2026-11-04",
        f"codigo-que-nao-existe;{plataforma['codigo']};X → Y;schema;a.b;a.b;prd;;;;;;;;databricks;2026-11-04",
    )
    texto = relatorio_em_csv(r).decode("utf-8-sig")
    assert "fulano" not in texto and "codigo-que-nao-existe" not in texto


def test_ativo_com_todas_as_linhas_rejeitadas_aparece_consolidado(pontas, sessao):
    sistema, plataforma = pontas
    linhas = [
        x.replace("MANAGED · DELTA", "dono a@b.com.br")
        for x in _linhas_do_sistema(sistema, plataforma)[4:6]
    ]
    r = _rodar(sessao, *linhas)
    assert _por_ativo(r)[sistema["codigo"]][0] == "rejeitado"


def test_simular_nao_escreve_nada(pontas, sessao):
    """Revisão: a simulação só lê e compara; sem DELETE, INSERT nem evento."""
    from sqlalchemy import event

    sistema, plataforma = pontas
    escritas = []

    def anotar(_c, _cursor, sql, *_):
        if sql.lstrip().upper().startswith(("INSERT", "DELETE", "UPDATE")):
            escritas.append(sql)

    conexao = sessao.connection()
    event.listen(conexao, "before_cursor_execute", anotar)
    try:
        _rodar(sessao, *_linhas_do_sistema(sistema, plataforma), aplicar=False)
    finally:
        event.remove(conexao, "before_cursor_execute", anotar)
    assert escritas == []


def test_aplicar_confirma_cada_ativo(pontas, sessao):
    sistema, plataforma = pontas
    confirmados = []
    importar(
        sessao,
        ler_csv(_csv(*_linhas_do_sistema(sistema, plataforma))),
        aplicar=True,
        confirmar=lambda: confirmados.append(1),
    )
    assert confirmados == [1]


def test_comando_com_cabecalho_errado_ainda_escreve_o_relatorio(tmp_path):
    from app.comandos.importar_detalhes_da_varredura import main

    ruim = tmp_path / "ruim.csv"
    ruim.write_bytes("ativo;nome\nx;y\n".encode("utf-8-sig"))
    assert main(["--arquivo", str(ruim)]) == 2
    relatorio = (tmp_path / "relatorio_ruim.csv").read_text(encoding="utf-8-sig")
    assert "arquivo" in relatorio and "rejeitado" in relatorio
