"""Painel do Inventário de Agentes de IA (IA-4): visão geral, temas e detalhe de consumo.

As nove fixtures entram pela rota de importação, com data de referência 2026-11-24, e cada
resposta é conferida com o bloco correspondente de `esperado.json` (CA-11).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.casos_de_uso import painel_inventario_ia as painel
from app.configuracao import Configuracao
from tests import apoio_de_ativos as apoio
from tests.test_importar_inventario_ia import (  # noqa: F401 - fixtures da suíte
    TIPOS,
    _acao,
    _cache_limpo,
    _engine,
    _enviar,
    _instrucoes,
    cliente,
    csrf,
    guardados,
    limite,
    sessao,
)

ESPERADO = json.loads(
    (Path(__file__).parent / "fixtures/inventario_ia/esperado.json").read_text(encoding="utf-8")
)
URL = "/api/inventario-ia"
DATA = "2026-11-24"

#: Indicadores de `esperado.json` com outro nome no contrato (`Indicadores` do OpenAPI).
_NOMES_NO_CONTRATO = {
    "agentes_ativos": "agentes_declarativos_ativos",
    "respostas": "respostas_declarativos",
    "com_um_usuario": "declarativos_com_um_usuario",
}
#: Gráfico clicável -> (campo do rótulo, campo do total), para conferir o bloco `cliques`.
_CLICAVEIS = {
    "plataformas": ("plataforma", "total"),
    "funil": ("etapa", "agentes"),
    "categorias": ("categoria", "total"),
    "lacunas": ("lacuna", "agentes"),
    "capacidades": ("capacidade", "agentes"),
    "empresas": ("empresa", "agentes_criados"),
}


def _importar(cliente, csrf, tipos) -> None:  # noqa: F811
    for tipo in tipos:
        enviada = _enviar(cliente, csrf, tipo, data_referencia=DATA)
        if enviada["status"] == "aguardando_confirmacao":
            enviada = _acao(cliente, csrf, enviada, "confirmacao")
        assert enviada["status"] == "concluido", (tipo, enviada["status"])


@pytest.fixture
def carregado(cliente, csrf, guardados, limite):  # noqa: F811
    limite("0.25")  # a nota do 09: com 5%, os usuários ativos das fixtures são rejeitados
    _importar(cliente, csrf, TIPOS)
    return cliente


def _get(cliente, csrf, caminho, **parametros):  # noqa: F811
    resposta = cliente.get(f"{URL}{caminho}", params=parametros, headers=csrf)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _sem(linhas, *campos):
    return [{k: v for k, v in linha.items() if k not in campos} for linha in linhas]


# -- CA-11 ----------------------------------------------------------------------------------------


def test_os_indicadores_reproduzem_os_kpis(carregado, csrf):  # noqa: F811
    obtido = _get(carregado, csrf, "/painel")
    assert obtido["data_referencia"] == DATA
    indicadores = obtido["indicadores"]
    blocos = (
        "kpis_inventario",
        "kpis_uso",
        "kpis_declarativos",
        "kpis_consumo",
        "kpis_consumo_tenant",
    )
    for bloco in blocos:
        for nome, valor in ESPERADO[bloco].items():
            if nome == "datas_corrigidas":
                continue  # contagem da importação, não indicador do contrato
            assert indicadores[_NOMES_NO_CONTRATO.get(nome, nome)] == valor, nome
    assert indicadores["itens_consolidados"] == ESPERADO["itens"]["total"]
    assert indicadores["fluxos_power_automate"] == ESPERADO["itens"]["fluxos"]


def test_os_onze_graficos_reproduzem_os_blocos(carregado, csrf):  # noqa: F811
    graficos = _get(carregado, csrf, "/painel")["graficos"]
    for campo in ("plataformas", "criacao_mensal", "funil", "categorias", "lacunas", "empresas"):
        assert _sem(graficos[campo], "filtro") == ESPERADO[campo], campo
    assert _sem(graficos["capacidades"], "filtro", "codigo") == ESPERADO["capacidades"]
    assert _sem(graficos["adocao_top"], "chave_item") == ESPERADO["adocao_top"]
    assert graficos["consumo_diario"] == ESPERADO["consumo_diario"]
    for campo, nome in (("consumo_por_modelo", "modelo"), ("consumo_por_recurso", "recurso")):
        esperado = [{"nome": linha[nome], **_sem([linha], nome)[0]} for linha in ESPERADO[campo]]
        assert graficos[campo] == esperado, campo


def test_cada_barra_traz_o_filtro_e_o_total_do_bloco_cliques(carregado, csrf):  # noqa: F811
    graficos = _get(carregado, csrf, "/painel")["graficos"]
    conferidos = 0
    for clique in ESPERADO["cliques"]:
        if clique["grafico"] not in _CLICAVEIS:
            continue
        rotulo, total = _CLICAVEIS[clique["grafico"]]
        linha = next(x for x in graficos[clique["grafico"]] if x[rotulo] == clique["rotulo"])
        assert (linha["filtro"], linha[total]) == (clique["filtro"], clique["total"]), clique
        conferidos += 1
    assert conferidos == 28


def test_o_tema_de_consumo_e_o_detalhe_reproduzem_os_blocos(carregado, csrf):  # noqa: F811
    consumo = _get(carregado, csrf, "/painel/temas/consumo")
    assert consumo["tema"] == "consumo"
    assert _sem(consumo["top_agentes"], "chave_item") == ESPERADO["consumo_top_agentes"]
    assert all(linha["chave_item"] for linha in consumo["top_agentes"])
    assert consumo["dias_maior_consumo"][0] == {"data_uso": "2026-11-03", "total": 5920.5}
    assert consumo["consumo_diario"] == ESPERADO["consumo_diario"]
    for campo, bloco, nome in (
        ("por_modelo", "consumo_por_modelo", "modelo"),
        ("por_recurso", "consumo_por_recurso", "recurso"),
    ):
        esperado = [{"nome": linha[nome], **_sem([linha], nome)[0]} for linha in ESPERADO[bloco]]
        assert consumo[campo] == esperado, campo
    dia = _get(carregado, csrf, "/consumo/detalhe", tipo="dia", valor="2026-11-03")
    assert dia["ambientes"] == ESPERADO["consumo_dia_por_ambiente"] and dia["agentes"] == []
    modelo = ESPERADO["parametros"]["consumo_agentes_de_um_modelo"]["modelo"]
    detalhe = _get(carregado, csrf, "/consumo/detalhe", tipo="modelo", valor=modelo)
    assert _sem(detalhe["agentes"], "chave_item", "pos") == ESPERADO["consumo_agentes_de_um_modelo"]
    recurso = _get(carregado, csrf, "/consumo/detalhe", tipo="recurso", valor="Agent action")
    por_recurso = {linha["recurso"]: linha for linha in ESPERADO["consumo_por_recurso"]}
    acao = por_recurso["Agent action"]
    assert len(recurso["agentes"]) == min(acao["agentes"], 10)
    assert sum(a["nao_faturados"] for a in recurso["agentes"]) == pytest.approx(
        acao["nao_faturados"]
    )
    assert recurso["ambientes"] == []


def test_os_temas_de_origem_classificacao_e_adocao(carregado, csrf):  # noqa: F811
    origem = _get(carregado, csrf, "/painel/temas/origem")
    assert origem["criacao_mensal"] == ESPERADO["criacao_mensal"]
    datas = [item["criado_em"] for item in origem["recentes"]]
    assert 0 < len(datas) <= 8 and datas == sorted(datas, reverse=True)
    assert "consumo_alto" in {a for item in origem["recentes"] for a in item["alertas"]}
    classificacao = _get(carregado, csrf, "/painel/temas/classificacao")
    assert _sem(classificacao["funil"], "filtro") == ESPERADO["funil"]
    adocao = _get(carregado, csrf, "/painel/temas/adocao")
    sessoes = [item["total_sessoes"] for item in adocao["mais_sessoes"]]
    assert (
        sessoes == sorted(sessoes, reverse=True)
        and _sem(adocao["empresas"], "filtro") == (ESPERADO["empresas"])
    )


def test_o_limite_de_consumo_alto_vem_da_configuracao(carregado, csrf, monkeypatch):  # noqa: F811
    alto = Configuracao(_env_file=None, inventario_ia_consumo_alto=100000)
    monkeypatch.setattr(painel, "obter_configuracao", lambda: alto)
    recentes = _get(carregado, csrf, "/painel/temas/origem")["recentes"]
    assert "consumo_alto" not in {a for item in recentes for a in item["alertas"]}


# -- CA-17, CA-18 ---------------------------------------------------------------------------------


def test_sem_arquivo_nenhum_tudo_vem_vazio_sem_erro(cliente, csrf):  # noqa: F811
    obtido = _get(cliente, csrf, "/painel")
    assert obtido["data_referencia"] is None
    assert set(obtido["indicadores"].values()) == {None}
    assert all(linhas == [] for linhas in obtido["graficos"].values())
    assert {f["situacao"] for f in obtido["fontes"]} == {"nao_enviado"} and len(
        obtido["fontes"]
    ) == 9
    for tema in ("origem", "classificacao", "adocao", "consumo"):
        pagina = _get(cliente, csrf, f"/painel/temas/{tema}")
        assert pagina.pop("tema") == tema
        assert set(pagina.pop("indicadores").values()) == {None}
        assert all(linhas == [] for linhas in pagina.values()), tema
    assert _get(cliente, csrf, "/consumo/detalhe", tipo="dia", valor=DATA)["ambientes"] == []


def test_relatorio_sem_inventario_nao_aparece(cliente, csrf, guardados):  # noqa: F811
    _importar(cliente, csrf, ["consumo_agente"])
    obtido = _get(cliente, csrf, "/painel")
    assert set(obtido["indicadores"].values()) == {None}
    assert obtido["graficos"]["consumo_por_modelo"] == []


def test_so_com_o_inventario_o_painel_funciona_e_o_resto_fica_nulo(cliente, csrf, guardados):  # noqa: F811
    _importar(cliente, csrf, ["inventario_agentes"])
    obtido = _get(cliente, csrf, "/painel")
    indicadores = obtido["indicadores"]
    assert (
        indicadores["registros_inventario"] == ESPERADO["kpis_inventario"]["registros_inventario"]
    )
    assert indicadores["usuarios_ativos"] is None and indicadores["creditos_faturados"] is None
    assert obtido["graficos"]["plataformas"] and obtido["graficos"]["consumo_diario"] == []
    situacoes = {f["tipo_arquivo"]: f["situacao"] for f in obtido["fontes"]}
    assert situacoes["inventario_agentes"] in {"carregado", "carregado_com_aviso"}
    assert situacoes["consumo_agente"] == "nao_enviado"


# -- parâmetros, perfil e CA-19 -------------------------------------------------------------------


def test_tema_ou_detalhe_invalido_e_422(cliente, csrf):  # noqa: F811
    assert cliente.get(f"{URL}/painel/temas/outro", headers=csrf).status_code == 422
    sem_valor = cliente.get(f"{URL}/consumo/detalhe", params={"tipo": "dia"}, headers=csrf)
    assert sem_valor.status_code == 422
    for valor in ("03/11/2026", "20261103", "2026-W45-1", "2026-02-30"):
        dia_ruim = cliente.get(
            f"{URL}/consumo/detalhe", params={"tipo": "dia", "valor": valor}, headers=csrf
        )
        assert dia_ruim.status_code == 422 and "AAAA-MM-DD" in dia_ruim.json()["detalhe"], valor
    outro_tipo = cliente.get(
        f"{URL}/consumo/detalhe", params={"tipo": "semana", "valor": DATA}, headers=csrf
    )
    assert outro_tipo.status_code == 422


def test_o_perfil_comum_le_o_painel(cliente, sessao):  # noqa: F811
    comum = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get(f"{URL}/painel", headers=comum).status_code == 200
    assert cliente.get(f"{URL}/painel/temas/origem", headers=comum).status_code == 200


def test_nenhuma_resposta_do_painel_traz_as_instrucoes(carregado, csrf):  # noqa: F811
    instrucoes = _instrucoes()
    assert instrucoes
    corpos = [carregado.get(f"{URL}/painel", headers=csrf).text]
    for tema in ("origem", "classificacao", "adocao", "consumo"):
        corpos.append(carregado.get(f"{URL}/painel/temas/{tema}", headers=csrf).text)
    modelo = ESPERADO["parametros"]["consumo_agentes_de_um_modelo"]["modelo"]
    for tipo, valor in (("dia", "2026-11-03"), ("modelo", modelo), ("recurso", "Agent action")):
        detalhe = carregado.get(
            f"{URL}/consumo/detalhe", params={"tipo": tipo, "valor": valor}, headers=csrf
        )
        corpos.append(detalhe.text)
    for corpo in corpos:
        assert not any(trecho in corpo for trecho in instrucoes)


def test_destaque_so_ordena_por_coluna_conhecida():
    from app.banco.consultas_do_inventario_ia import destaque

    assert ":limite" in str(destaque("criado_em"))
    with pytest.raises(ValueError, match="desconhecida"):
        destaque("nome; drop table ia_item")


def test_o_contrato_publica_o_discriminador_do_tema():
    from main import app

    resposta = app.openapi()["paths"]["/api/inventario-ia/painel/temas/{tema}"]["get"]
    esquema = resposta["responses"]["200"]["content"]["application/json"]["schema"]
    assert esquema["discriminator"]["propertyName"] == "tema"
    assert "tema" in app.openapi()["components"]["schemas"]["TemaOrigem"]["required"]
