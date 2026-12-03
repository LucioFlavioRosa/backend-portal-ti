"""Varreduras na plataforma, V1: identificadores técnicos do ativo."""

# ruff: noqa: F401, F811

import csv
import io

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import Ativo, AtivoEvento
from app.dominio.erros import RegraViolada
from app.dominio.identificadores import (
    TipoDeIdentificador,
    conferir,
    normalizar,
    rotulo_curto,
)
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao

GUID = "7f257308-e006-4eaf-8fc6-f40b40cfb18c"

ENTRA = TipoDeIdentificador(
    codigo="entra_app_id",
    rotulo="Entra ID · ID do aplicativo (appId)",
    formato=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
    exemplo=GUID,
)
GRUPO = TipoDeIdentificador(
    codigo="azure_grupo_de_recursos",
    rotulo="Azure · grupo de recursos",
    formato=r"^[-\w._()]{1,90}$",
    exemplo="rg-analytics-bi-prd",
)
OUTRO = TipoDeIdentificador(
    codigo="outro", rotulo="Outro", formato=r"^.{1,300}$", exemplo="—"
)


# -- domínio, sem banco ------------------------------------------------------------------


def test_normaliza_com_trim_e_minusculas():
    assert normalizar("  RG-Analytics-BI-PRD ") == "rg-analytics-bi-prd"


def test_formato_errado_diz_o_exemplo():
    with pytest.raises(RegraViolada, match=GUID):
        conferir(ENTRA, "nao-e-guid", None)


def test_formato_certo_devolve_o_valor_sem_espacos():
    assert conferir(GRUPO, "  rg-analytics-bi-prd ", None) == "rg-analytics-bi-prd"


def test_outro_exige_observacao():
    with pytest.raises(RegraViolada, match="observação"):
        conferir(OUTRO, "qualquer coisa", "  ")
    assert conferir(OUTRO, "qualquer coisa", "nome no Zabbix") == "qualquer coisa"


def test_rotulo_curto_e_a_ferramenta():
    assert rotulo_curto(ENTRA) == "Entra ID"
    assert rotulo_curto(OUTRO) == "Outro"


# -- pela API ------------------------------------------------------------------------------


def _ativo(cliente, sessao):
    """Registrado pelo superusuário; o teste segue como owner (Comum, responsável técnico)."""
    a = apoio.registrar(cliente, apoio.entra_com_papel(cliente, sessao), apoio.area(sessao).id)
    return a, apoio.entra(cliente, apoio.owner(sessao, a["id"]))


def _adicionar(cliente, csrf, ativo, tipo, valor, **extra):
    return cliente.post(
        f"/api/ativos/{ativo['id']}/identificadores",
        json={"tipo": tipo, "valor": valor, **extra},
        headers=csrf,
    )



def test_oraculo_1_guid_invalido_e_422_com_o_exemplo(cliente, sessao):
    a, h = _ativo(cliente, sessao)
    r = _adicionar(cliente, h, a, "entra_app_id", "app-do-scae")
    assert r.status_code == 422
    assert GUID in r.json()["detalhe"]


def test_oraculo_2_grupo_compartilhado_grava_e_avisa(cliente, sessao):
    primeiro, _ = _ativo(cliente, sessao)
    segundo, _ = _ativo(cliente, sessao)
    # Um só para os dois ativos: o superusuário.
    arquitetura = apoio.entra_com_papel(cliente, sessao)
    grupo = f"rg-compartilhado-{apoio.sufixo()}"
    r1 = _adicionar(cliente, arquitetura, primeiro, "azure_grupo_de_recursos", grupo)
    assert r1.status_code == 201, r1.text
    assert r1.json()["avisos"] == []
    r2 = _adicionar(cliente, arquitetura, segundo, "azure_grupo_de_recursos", grupo.upper())
    assert r2.status_code == 201, r2.text
    assert r2.json()["avisos"] == [{"ativo_id": primeiro["id"], "nome": primeiro["nome"]}]
    lista = cliente.get(f"/api/ativos/{segundo['id']}/identificadores").json()
    assert lista[0]["outros_ativos"] == [{"id": primeiro["id"], "nome": primeiro["nome"]}]
    assert lista[0]["rotulo"] == "Azure · grupo de recursos"


def test_duplicado_no_mesmo_ativo_e_409(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    assert _adicionar(cliente, arquitetura, a, "databricks_catalogo", "aegea_x").status_code == 201
    r = _adicionar(cliente, arquitetura, a, "databricks_catalogo", "  aegea_x ")
    assert r.status_code == 409
    assert r.json()["detalhe"] == "Este identificador já está no ativo."


def test_oraculo_3_quem_nao_tem_a_bandeira_nao_recebe_a_chave(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    assert _adicionar(cliente, arquitetura, a, "entra_app_id", GUID).status_code == 201
    com = cliente.get(f"/api/ativos/{a['id']}").json()
    assert [i["valor"] for i in com["identificadores"]] == [GUID]
    apoio.entra_com_papel(cliente, sessao, "comum")
    sem = cliente.get(f"/api/ativos/{a['id']}").json()
    assert "identificadores" not in sem


def test_oraculo_4_owner_e_comum_nao_leem_o_mapa(cliente, sessao):
    _ativo(cliente, sessao)
    assert cliente.get("/api/identificadores").status_code == 403
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get("/api/identificadores").status_code == 403


@pytest.mark.parametrize("quem", ["comum", "owner_de_outro_ativo"])
def test_quem_nao_e_owner_deste_ativo_nao_mexe(cliente, sessao, quem):
    a, arquitetura = _ativo(cliente, sessao)
    criado = _adicionar(cliente, arquitetura, a, "entra_app_id", GUID).json()
    if quem == "comum":
        outro = apoio.entra_com_papel(cliente, sessao, "comum")
    else:
        _, outro = _ativo(cliente, sessao)
    assert cliente.get(f"/api/ativos/{a['id']}/identificadores").status_code == 403
    assert _adicionar(cliente, outro, a, "entra_app_id", GUID).status_code == 403
    url = f"/api/ativos/{a['id']}/identificadores/{criado['id']}"
    assert cliente.delete(url, headers=outro).status_code == 403


def test_o_superusuario_mantem_sem_recorte_de_torre(cliente, sessao):
    """Superusuário com escopo antigo de torre mantém identificador de qualquer ativo."""
    a, _ = _ativo(cliente, sessao)
    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario", irrestrito=False)
    assert _adicionar(cliente, csrf, a, "entra_app_id", GUID).status_code == 201


def test_oraculo_5_historico_sem_o_valor(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    criado = _adicionar(cliente, arquitetura, a, "entra_app_id", GUID).json()
    url = f"/api/ativos/{a['id']}/identificadores/{criado['id']}"
    assert cliente.delete(url, headers=arquitetura).status_code == 204
    apoio.entra_com_papel(cliente, sessao, "comum")
    itens = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    textos = [i["texto"] for i in itens]
    assert "Identificador técnico adicionado (Entra ID)" in textos
    assert "Identificador técnico removido (Entra ID)" in textos
    assert not any(GUID in str(i) for i in itens)


def test_mexer_nos_identificadores_nao_muda_a_versao_do_ativo(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    antes = sessao.get(Ativo, a["id"]).versao
    _adicionar(cliente, arquitetura, a, "illumio_rotulo_app", "AEAGEA-PRD-DBW-BI")
    sessao.expire_all()
    assert sessao.get(Ativo, a["id"]).versao == antes


def test_outro_sem_observacao_e_422(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    assert _adicionar(cliente, arquitetura, a, "outro", "x").status_code == 422
    r = _adicionar(cliente, arquitetura, a, "outro", "x", observacao="nome no Zabbix")
    assert r.status_code == 201


def test_tipo_desconhecido_e_422(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    assert _adicionar(cliente, arquitetura, a, "aws_conta", "123").status_code == 422


def test_remover_de_outro_ativo_e_404(cliente, sessao):
    a, _ = _ativo(cliente, sessao)
    b, _ = _ativo(cliente, sessao)
    arquitetura = apoio.entra_com_papel(cliente, sessao)
    criado = _adicionar(cliente, arquitetura, a, "entra_app_id", GUID).json()
    url = f"/api/ativos/{b['id']}/identificadores/{criado['id']}"
    assert cliente.delete(url, headers=arquitetura).status_code == 404


def test_o_mapa_inteiro_e_o_csv(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    catalogo = f"aegea_{apoio.sufixo()}"
    _adicionar(cliente, arquitetura, a, "databricks_catalogo", catalogo)
    # O mapa de todos os ativos é só do superusuário.
    apoio.entra_com_papel(cliente, sessao)
    todos = cliente.get("/api/identificadores", params={"tipo": "databricks_catalogo"}).json()
    linha = next(x for x in todos if x["valor"] == catalogo)
    assert (linha["ativo_id"], linha["nome"], linha["tipo"]) == (
        a["id"],
        a["nome"],
        "databricks_catalogo",
    )
    assert "codigo" in linha
    r = cliente.get("/api/identificadores", params={"formato": "csv"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.content.startswith("﻿".encode())
    leitor = csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";")
    assert any(x["valor"] == catalogo and x["ativo_id"] == a["id"] for x in leitor)


def test_eu_traz_a_bandeira(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "superusuario")
    assert cliente.get("/api/eu").json()["bandeiras"]["mantem_identificadores"] is True
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get("/api/eu").json()["bandeiras"]["mantem_identificadores"] is False


def test_evento_nao_guarda_o_valor_nem_nos_dados(cliente, sessao):
    a, arquitetura = _ativo(cliente, sessao)
    _adicionar(cliente, arquitetura, a, "entra_app_id", GUID)
    eventos = sessao.scalars(select(AtivoEvento).where(AtivoEvento.ativo_id == a["id"])).all()
    assert eventos and not any(GUID in (e.texto + str(e.dados)) for e in eventos)


def test_os_tipos_so_para_superusuario_e_owner(cliente, sessao):
    _ativo(cliente, sessao)
    tipos = cliente.get("/api/identificadores/tipos").json()
    assert [t["codigo"] for t in tipos][:3] == [
        "azure_grupo_de_recursos",
        "azure_tag_aplicacao",
        "entra_app_id",
    ]
    entra = next(t for t in tipos if t["codigo"] == "entra_app_id")
    assert (entra["rotulo"], entra["exemplo"]) == ("Entra ID · ID do aplicativo (appId)", GUID)
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get("/api/identificadores/tipos").status_code == 403

def test_csv_neutraliza_formula():
    """Célula que começa com = + - @ abriria como fórmula no Excel: sai com apóstrofo."""
    from uuid import uuid4

    from app.casos_de_uso.consultar_identificadores import mapa_em_csv
    from app.esquemas.identificadores import LinhaDoMapaDeIdentificadores

    linha = LinhaDoMapaDeIdentificadores(
        ativo_id=uuid4(),
        codigo="SIS-1",
        nome="=HYPERLINK(\"http://x\")",
        tipo="outro",
        valor="-rg-estranho",
    )
    texto = mapa_em_csv([linha]).decode("utf-8-sig")
    [_, dados] = list(csv.reader(io.StringIO(texto), delimiter=";"))
    assert dados[2] == "'=HYPERLINK(\"http://x\")"
    assert dados[4] == "'-rg-estranho"
    assert dados[1] == "SIS-1"