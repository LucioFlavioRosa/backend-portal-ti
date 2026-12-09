"""Itens do Inventário de Agentes de IA (IA-5): lista, filtros, exportação, ficha e alertas.

As nove fixtures entram pela rota de importação; os totais vêm de `esperado.json` (CA-11, CA-14).
"""

from __future__ import annotations

import csv
import io

import pytest
from sqlalchemy import text

from app.dominio import itens_do_inventario_ia as regra
from tests import apoio_de_ativos as apoio
from tests.test_painel_inventario_ia import (  # noqa: F401 - fixtures da suíte
    ESPERADO,
    URL,
    _cache_limpo,
    _engine,
    _get,
    _importar,
    _instrucoes,
    carregado,
    cliente,
    csrf,
    guardados,
    limite,
    sessao,
)

_CODIGOS = [alerta.codigo for alerta in regra.alertas(5000, 90)]


def _itens(cliente, csrf, **filtro):  # noqa: F811
    return _get(cliente, csrf, "/itens", **filtro)


# -- CA-14, CA-11 ---------------------------------------------------------------------------------


def test_cada_clique_do_painel_abre_a_lista_com_o_total_da_barra(carregado, csrf):  # noqa: F811
    assert len(ESPERADO["cliques"]) == 47
    for clique in ESPERADO["cliques"]:
        pagina = _itens(carregado, csrf, **clique["filtro"], tamanho=100)
        assert pagina["total"] == clique["total"], clique
        assert len(pagina["itens"]) == min(clique["total"], 100)


def test_a_lista_reproduz_o_bloco_inventario_lista(carregado, csrf):  # noqa: F811
    filtro = dict(ESPERADO["parametros"]["inventario_lista"])
    pagina = _itens(carregado, csrf, **filtro)
    esperado = ESPERADO["inventario_lista"]
    assert pagina["total"] == esperado[0]["total_filtrado"]
    obtidos = pagina["itens"]
    assert [i["chave_item"] for i in obtidos] == [e["chave_item"] for e in esperado]
    for item, linha in zip(obtidos, esperado, strict=True):
        for campo in ("tipo", "origem", "nome", "plataforma", "status", "empresa", "ultimo_uso"):
            assert item[campo] == linha[campo], campo
        assert item["usuarios_ativos"] == linha["usuarios_ativos"]
        assert item["creditos_faturados"] == linha["creditos_faturados"]
        assert set(item["alertas"]) == {c for c in _CODIGOS if linha[f"al_{c}"]}


def test_os_alertas_somam_o_esperado_na_ordem_de_severidade(carregado, csrf):  # noqa: F811
    obtidos = _get(carregado, csrf, "/alertas")
    assert [a["codigo"] for a in obtidos] == _CODIGOS
    esperado = {**ESPERADO["alertas"], "desativacao": ESPERADO["alertas"]["marcado_desativacao"]}
    assert {a["codigo"]: a["total"] for a in obtidos} == {c: esperado[c] for c in _CODIGOS}
    consumo_alto = next(a for a in obtidos if a["codigo"] == "consumo_alto")
    assert "5.000" in consumo_alto["regra"] and consumo_alto["severidade"] == "alta"


def test_as_opcoes_de_filtro_contam_os_itens(carregado, csrf):  # noqa: F811
    opcoes = _get(carregado, csrf, "/itens/filtros")
    assert sum(o["total"] for o in opcoes["tipos"]) == ESPERADO["itens"]["total"]
    assert {o["valor"]: o["total"] for o in opcoes["tipos"]}["Fluxo"] == ESPERADO["itens"]["fluxos"]
    plataformas = {o["valor"]: o["total"] for o in opcoes["plataformas"]}
    for linha in ESPERADO["plataformas"]:
        assert plataformas[linha["plataforma"]] >= linha["total"]
    assert [o["valor"] for o in opcoes["alertas"]] == _CODIGOS
    assert all(o["rotulo"] for o in opcoes["alertas"])


# -- ordem, página e parâmetros -------------------------------------------------------------------


def test_ordem_padrao_por_sessoes_e_nome_crescente_com_nulos_no_fim(carregado, csrf):  # noqa: F811
    padrao = _itens(carregado, csrf, tamanho=100)["itens"]
    chaves = [(-i["total_sessoes"], i["nome"] is None, i["nome"] or "") for i in padrao]
    assert chaves == sorted(chaves)
    por_nome = _itens(carregado, csrf, ordenar="nome", tamanho=100)["itens"]
    nomes = [i["nome"] for i in por_nome]
    preenchidos = [n for n in nomes if n is not None]
    assert nomes[: len(preenchidos)] == preenchidos == sorted(preenchidos)
    for direcao in ("asc", "desc"):
        usos = [
            i["ultimo_uso"]
            for i in _itens(carregado, csrf, ordenar="ultimo_uso", direcao=direcao, tamanho=100)[
                "itens"
            ]
        ]
        preenchidos = [u for u in usos if u is not None]
        assert usos[: len(preenchidos)] == preenchidos, direcao
        assert preenchidos == sorted(preenchidos, reverse=direcao == "desc")


def test_paginas_nao_repetem_item(carregado, csrf):  # noqa: F811
    primeira = _itens(carregado, csrf, tamanho=4, pagina=1)
    segunda = _itens(carregado, csrf, tamanho=4, pagina=2)
    assert primeira["total"] == segunda["total"] == ESPERADO["itens"]["total"]
    chaves = {i["chave_item"] for i in primeira["itens"]}
    assert len(chaves) == 4 and not chaves & {i["chave_item"] for i in segunda["itens"]}
    alem = _itens(carregado, csrf, tamanho=100, pagina=99)
    assert alem["itens"] == [] and alem["total"] == ESPERADO["itens"]["total"]


def test_a_busca_trata_curinga_como_texto(carregado, csrf):  # noqa: F811
    assert _itens(carregado, csrf, q="%")["total"] == 0
    assert _itens(carregado, csrf, q="_%_")["total"] == 0
    chave = _itens(carregado, csrf)["itens"][0]["chave_item"]
    assert _itens(carregado, csrf, q=chave[1:-1].lower())["total"] >= 1


@pytest.mark.parametrize(
    "parametros",
    [
        {"origem": "tenant,outro"},
        {"origem": "tenant,"},
        {"mes": "2026-1"},
        {"mes": "2026-13"},
        {"pagina": 100_001},
        {"ordenar": "chave_item"},
        {"direcao": "subindo"},
        {"tamanho": 101},
        {"alerta": "qualquer"},
        {"status": "Ativo"},
    ],
)
def test_parametro_fora_do_contrato_e_422(cliente, csrf, parametros):  # noqa: F811
    resposta = cliente.get(f"{URL}/itens", params=parametros, headers=csrf)
    assert resposta.status_code == 422, parametros


# -- CA-16 ----------------------------------------------------------------------------------------


def test_a_exportacao_traz_os_itens_do_filtro_em_csv_com_bom(carregado, csrf):  # noqa: F811
    resposta = carregado.get(
        f"{URL}/itens/exportacao", params={"origem": "tenant", "uso": "com"}, headers=csrf
    )
    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/csv")
    assert "attachment" in resposta.headers["content-disposition"]
    assert resposta.content.startswith(b"\xef\xbb\xbf")
    linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas[0] == list(regra.COLUNAS_DA_EXPORTACAO)
    chaves = [linha[0] for linha in linhas[1:]]
    assert chaves == [e["chave_item"] for e in ESPERADO["inventario_lista"]]
    assert "@" not in resposta.content.decode("utf-8-sig")


@pytest.mark.parametrize(
    ("valor", "celula"),
    [
        ("=1+1", "'=1+1"),
        ("-2", "'-2"),
        ("@soma", "'@soma"),
        (None, ""),
        (["sem_dono", "sem_uso"], "sem_dono, sem_uso"),
        ("Agente", "Agente"),
        (" =1+1", "' =1+1"),
        ("\n@x", "'\n@x"),
        ("|cmd", "'|cmd"),
        ("\ttexto", "'\ttexto"),
        (["a", "=x"], "a, '=x"),
    ],
)
def test_celula_de_planilha_nao_vira_formula(valor, celula):
    assert regra.celula_de_planilha(valor) == celula


# -- ficha, CA-19 ---------------------------------------------------------------------------------


def test_a_ficha_traz_alertas_capacidades_e_o_responsavel(carregado, csrf):  # noqa: F811
    linha = ESPERADO["inventario_lista"][0]
    ficha = _get(carregado, csrf, f"/itens/{linha['chave_item']}")
    assert ficha["chave_item"] == linha["chave_item"] and ficha["historico"] == []
    assert {a["codigo"] for a in ficha["alertas"]} == {c for c in _CODIGOS if linha[f"al_{c}"]}
    assert ficha["tem_dono"] == (ficha["responsavel_email"] is not None)
    assert ficha["responsavel_email"] is None or "@" in ficha["responsavel_email"]
    assert set(ficha["capacidades"]) >= {"tem_instrucoes", "custom_actions"}
    assert ficha["data_referencia"] == "2026-11-24"


def test_a_ficha_traz_o_historico_do_mais_recente_e_o_autor(carregado, csrf, sessao):  # noqa: F811
    chave = ESPERADO["inventario_lista"][0]["chave_item"]
    autor = apoio.usuario_com_papel(sessao, "comum")
    for tipo, quando in (
        ("revisao_solicitada", "2026-11-01"),
        ("desativacao_marcada", "2026-11-02"),
    ):
        sessao.execute(
            text(
                "insert into ia_agente_evento (chave_item, tipo, descricao, autor, criado_em)"
                " values (:chave, :tipo, 'evento de teste', :autor, cast(:quando as timestamptz))"
            ),
            {"chave": chave, "tipo": tipo, "autor": autor.id, "quando": quando},
        )
    sessao.flush()
    historico = _get(carregado, csrf, f"/itens/{chave}")["historico"]
    assert [e["tipo"] for e in historico] == ["desativacao_marcada", "revisao_solicitada"]
    assert {e["autor"] for e in historico} == {autor.nome}


def test_item_de_catalogo_da_microsoft_mostra_o_fornecedor(carregado, csrf):  # noqa: F811
    catalogo = _itens(carregado, csrf, origem="catalogo", tamanho=100)["itens"]
    assert catalogo and all(item["fornecedor"] for item in catalogo)


def test_chave_que_nao_existe_e_404(carregado, csrf):  # noqa: F811
    assert carregado.get(f"{URL}/itens/nao-existe", headers=csrf).status_code == 404


def test_nenhuma_resposta_de_itens_traz_as_instrucoes(carregado, csrf):  # noqa: F811
    instrucoes = _instrucoes()
    chaves = [i["chave_item"] for i in _itens(carregado, csrf, tamanho=100)["itens"]]
    corpos = [
        carregado.get(f"{URL}/itens", params={"tamanho": 100}, headers=csrf).text,
        carregado.get(f"{URL}/itens/exportacao", headers=csrf).content.decode("utf-8-sig"),
        *(carregado.get(f"{URL}/itens/{chave}", headers=csrf).text for chave in chaves),
    ]
    for corpo in corpos:
        assert not any(trecho in corpo for trecho in instrucoes)


def test_o_e_mail_do_responsavel_so_sai_na_ficha(carregado, csrf):  # noqa: F811
    assert "@" not in carregado.get(f"{URL}/itens", params={"tamanho": 100}, headers=csrf).text
    assert "@" not in carregado.get(f"{URL}/itens/filtros", headers=csrf).text


# -- CA-17 e perfil -------------------------------------------------------------------------------


def test_sem_inventario_a_lista_vem_vazia_e_a_ficha_nao_existe(cliente, csrf, guardados):  # noqa: F811
    _importar(cliente, csrf, ["consumo_agente"])
    assert _itens(cliente, csrf) == {"itens": [], "total": 0, "pagina": 1, "tamanho": 10}
    assert {a["total"] for a in _get(cliente, csrf, "/alertas")} == {0}
    assert all(not v for v in _get(cliente, csrf, "/itens/filtros").values())
    exportado = cliente.get(f"{URL}/itens/exportacao", headers=csrf).content
    assert exportado.decode("utf-8-sig").count("\r\n") == 1
    chave = "C_" + "d" * 8
    assert cliente.get(f"{URL}/itens/{chave}", headers=csrf).status_code == 404


def test_o_perfil_comum_le_a_lista_e_os_alertas(cliente, sessao):  # noqa: F811
    comum = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"{URL}/itens", headers=comum).status_code == 200
    assert cliente.get(f"{URL}/alertas", headers=comum).status_code == 200


def test_a_lista_calcula_a_view_dos_itens_uma_vez_so():
    from app.banco.consultas_do_inventario_ia import lista_de_itens

    sql = str(lista_de_itens("total_sessoes", False, paginada=True))
    assert sql.startswith("with ia_item as materialized (select * from ia_item) ")
