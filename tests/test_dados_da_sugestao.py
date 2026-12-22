"""Envio único da varredura bruta, com banco: os dados da sugestão ficam guardados até a decisão.

CA-1 (guarda o dado da ponta que só casa por sugestão), CA-2 (confirmar faz o dado entrar na
hora), CA-3 (descartar apaga), CA-4 (30 dias), CA-5 (nada pessoal; sem sugestão, nada guardado;
recurso da Azure não entra) e CA-6 (ativo desativado não recebe; a coleta mais nova substitui).
Arquivos sintéticos com o cabeçalho dos reais; nomes, GUIDs e e-mails inventados.
"""

# ruff: noqa: F401, F811

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

from app.banco.tabelas_ativos import DadoDaSugestao
from tests.test_aplicar_varredura_azure_entra import (
    _da_carga,
    _ficha,
    _identificar,
    _importar,
    _simular,
)
from tests.test_casamento_com_ativos import _decidir
from tests.test_casamento_entre_fontes import APP_DADOS, PESSOA, _uso_do_aplicativo
from tests.test_importacao_bruta import URL
from tests.test_manter_dependencias import _cache_limpo, area, cliente, csrf, sessao


def _guardados(sessao, iid: str | None = None) -> list[DadoDaSugestao]:
    consulta = select(DadoDaSugestao).execution_options(populate_existing=True)
    if iid is not None:
        consulta = consulta.where(DadoDaSugestao.importacao_id == UUID(iid))
    return list(sessao.scalars(consulta))


def test_ca1_ca5_a_simulacao_guarda_a_ponta_pendente_sem_dado_pessoal(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    guardados = _guardados(sessao, simulada["id"])
    assert {(g.papel, g.grupo, g.chave) for g in guardados} == {
        ("pendente", "detalhe_databricks", "tabela:cat.alfa.tabela"),
        ("pendente", "detalhe_databricks", "tabela_do_aplicativo:cat.alfa.tabela"),
    }
    do_schema = next(g for g in guardados if g.chave.startswith("tabela:"))
    assert (do_schema.ativo_id, do_schema.chaves_da_ponta) == (
        None, ["databricks_schema:cat.alfa", "databricks_catalogo:cat"]
    )
    do_app = next(g for g in guardados if g.chave.startswith("tabela_do_aplicativo:"))
    assert (do_app.ativo_id, do_app.chaves_da_outra) == (
        UUID(ativo["id"]), ["databricks_schema:cat.alfa", "databricks_catalogo:cat"]
    )
    assert all(g.guardado_ate is None for g in guardados)
    texto = json.dumps([[g.chave, g.contagens, g.chaves_da_ponta] for g in guardados])
    assert PESSOA not in texto and "@" not in texto and "fulana" not in texto


def test_ca1_ao_aplicar_fica_30_dias_o_dado_da_sugestao(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    antes = datetime.now(UTC)
    aplicada = _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    guardados = _guardados(sessao, aplicada["id"])
    assert {g.chave for g in guardados} == {
        "tabela:cat.alfa.tabela", "tabela_do_aplicativo:cat.alfa.tabela"
    }
    prazo = timedelta(days=30)
    for g in guardados:
        assert antes + prazo <= g.guardado_ate <= datetime.now(UTC) + prazo


def test_ca5_sem_sugestao_nada_fica_guardado_ao_aplicar(cliente, csrf, area, sessao):
    _da_carga(sessao)
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.zeta"))
    assert _guardados(sessao, simulada["id"])
    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert _guardados(sessao, simulada["id"]) == []
