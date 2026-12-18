"""Registro em fluxo único: o contrato no OpenAPI (CA-214) e as pré-checagens intactas (CA-215)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from main import app

PRECHECAGENS = ("/api/registro/identificacao", "/api/registro/funil", "/api/registro/profundidade")
#: O recorte do OpenAPI das três pré-checagens, tirado da `main` antes do registro em fluxo único.
#: Depois, só o acréscimo aprovado de `avisos.citado_sem_cadastro` na identificação (CA-427).
RECORTE_DA_MAIN = Path(__file__).parent / "fixtures/registro_unico/prechecagens_da_main.json"
CAMPOS_NOVOS = (
    "n2_id",
    "criticidade",
    "tolerancia",
    "cmdb_codigo",
    "acesso_suporte_url",
    "responsavel_negocio_id",
    "responsavel_negocio_informado",
    "respostas_da_ficha",
    "ligacoes",
    "sem_dados",
)


def _recorte_das_prechecagens(doc: dict) -> dict:
    """As três rotas e os esquemas que elas alcançam, seguindo as referências."""
    esquemas = doc["components"]["schemas"]
    recorte = {"paths": {r: doc["paths"][r] for r in PRECHECAGENS}, "schemas": {}}
    pendentes = [json.dumps(recorte["paths"])]
    while pendentes:
        texto = pendentes.pop()
        for nome, esquema in esquemas.items():
            if f'"#/components/schemas/{nome}"' in texto and nome not in recorte["schemas"]:
                recorte["schemas"][nome] = esquema
                pendentes.append(json.dumps(esquema))
    return recorte


@pytest.mark.parametrize("campo", CAMPOS_NOVOS)
def test_ca214_o_registro_mostra_cada_campo_novo_com_descricao(campo):
    propriedades = app.openapi()["components"]["schemas"]["RegistroDeAtivo"]["properties"]

    assert propriedades[campo]["description"].strip()


@pytest.mark.parametrize("modelo", ["RespostaDoRegistro", "LigacaoDoRegistro"])
def test_ca214_os_modelos_novos_descrevem_cada_campo(modelo):
    propriedades = app.openapi()["components"]["schemas"][modelo]["properties"]

    assert all(p.get("description", "").strip() for p in propriedades.values()), propriedades


def test_ca215_as_prechecagens_tem_o_contrato_da_main():
    esperado = json.loads(RECORTE_DA_MAIN.read_text(encoding="utf-8"))

    assert _recorte_das_prechecagens(app.openapi()) == esperado
