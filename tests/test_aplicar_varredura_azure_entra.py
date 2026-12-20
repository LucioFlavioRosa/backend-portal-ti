"""Aplicar a coleta da Azure e do Entra ID (varreduras brutas, etapa 3), com banco.

Arquivos sintéticos (os de `test_leitores_azure_entra`): host, IP, e-mail e dono nas colunas
proibidas, procurados depois no banco inteiro do ativo e na ficha.
"""

# ruff: noqa: F401, F811

from __future__ import annotations

import json
from datetime import date
from uuid import UUID

from sqlalchemy import select

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoAuditoria,
    AtivoEvento,
    AtivoHospedagem,
    Dependencia,
    DetalheDaVarredura,
    LoginDoAtivo,
)
from app.casos_de_uso.aplicar_varredura_azure_entra import (
    aplicar_coleta,
    aplicar_ligacao,
    aplicar_login,
)
from app.dominio.leitores import azure, entra
from app.dominio.leitores.coleta_azure_entra import ColetaAzureEntra
from app.dominio.login import LoginDaColeta
from tests import apoio_de_ativos as apoio
from tests.test_leitores_azure_entra import (
    APPINSIGHTS,
    PROIBIDOS,
    RECURSOS,
    SIGNINS,
    ULTIMA,
    VMS,
    linhas,
)
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

COLETA = date(2026, 12, 9)


def _coleta(comercial: str, sap: str) -> ColetaAzureEntra:
    """O que a simulação guardaria depois de casar: recursos, ligação e login de dois ativos."""
    coleta = ColetaAzureEntra()
    for x in linhas(RECURSOS):
        coleta.recurso(comercial, azure.ler_recurso("az_recursos_todos", x))
    coleta.recurso(sap, azure.ler_recurso("az_vms", linhas(VMS)[0]))
    for x in linhas(APPINSIGHTS):
        for lig in azure.ler_ligacoes("az_appinsights_dependencias_30d", x):
            coleta.ligacao(comercial, sap, lig)
    coleta.logins(comercial, entra.ler_logins(linhas(SIGNINS)[0]))
    coleta.ultima_atividade(comercial, entra.ler_ultima_atividade(linhas(ULTIMA)[0]))
    # Ida e volta pelo JSON da área de resultado, como a aplicação a lê.
    return ColetaAzureEntra.de_dict(json.loads(json.dumps(coleta.como_dict())))


def _da_carga(sessao) -> dict:
    """Um ativo como os da carga: sem onde roda declarado, para a sugestão entrar."""
    return apoio.registrar_como_carga(sessao)


def _ficha(cliente, ativo):
    r = cliente.get(f"/api/ativos/{ativo['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def test_ca463_ca464_ca465_aplicar_grava_detalhes_sugere_onde_roda_ligacao_e_login(
    cliente, csrf, area, sessao
):
    comercial, sap = _da_carga(sessao), _da_carga(sessao)
    total = aplicar_coleta(sessao, _coleta(comercial["id"], sap["id"]), COLETA)
    assert total["recursos_gravado"] == 2 and total["hospedagem_sugerida"] == 2
    assert total["ligacao_sugerida"] == 1 and total["login_gravado"] == 1

    # Onde roda: sugestão a confirmar, da Azure, nos dois.
    a = sessao.get(Ativo, UUID(comercial["id"]))
    assert (a.hospedagem_varredura_fonte, a.hospedagem_varredura_em) == ("azure", COLETA)
    assert not a.hospedagem_confirmada
    assert sessao.scalars(
        select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id)
    ).all() == ["azure"]

    # Ligação: dados, comercial → SAP, a confirmar, com a evidência das chamadas.
    (dep,) = sessao.scalars(
        select(Dependencia).where(Dependencia.origem_id == a.id, Dependencia.tipo == "dados")
    ).all()
    assert (str(dep.destino_id), dep.a_confirmar, dep.fonte) == (sap["id"], True, "varredura:azure")
    assert dep.varredura_evidencia == "App Insights: 1.241 chamadas, 5 falhas em 30 dias"

    # Ficha: login, detalhes da Azure e a ligação a confirmar.
    ficha = _ficha(cliente, comercial)
    assert ficha["login"] == {
        "fonte": "entra",
        "periodo_dias": 30,
        "sucesso": 1234,
        "falha": 12,
        "ultimo_login": "2026-12-08",
        "pessoas_distintas": None,
        "coletado_em": "2026-12-09",
    }
    assert ficha["detalhes_da_varredura"]["azure"] == {
        "coletado_em": "2026-12-09",
        "ligacoes": 1,
        "objetos": 3,
    }
    assert ficha["detalhes_da_varredura"]["databricks"] is None
    assert _ficha(cliente, sap)["login"] is None

    # Nada proibido no que ficou gravado do ativo nem na ficha.
    gravado = json.dumps(
        [
            [str(getattr(d, c.key)) for c in DetalheDaVarredura.__table__.columns]
            for d in sessao.scalars(select(DetalheDaVarredura))
        ]
        + [str(dep.varredura_evidencia)]
        + [e.texto for e in sessao.scalars(select(AtivoEvento).where(AtivoEvento.ativo_id == a.id))]
        + [
            str(x.valor_novo)
            for x in sessao.scalars(
                select(AtivoAuditoria).where(AtivoAuditoria.tabela == "login_do_ativo")
            )
        ]
    ) + json.dumps(ficha)
    assert not [p for p in PROIBIDOS if p.lower() in gravado.lower()]


def test_ca463_detalhes_da_azure_pela_api_com_filtro_e_csv(cliente, csrf, area, sessao):
    comercial, sap = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    aplicar_coleta(sessao, _coleta(comercial["id"], sap["id"]), COLETA)
    base = f"/api/ativos/{comercial['id']}/detalhes-da-varredura"
    resumo = cliente.get(base, params={"fonte": "azure"}).json()
    (lig,) = resumo["ligacoes"]
    assert lig["ligacao"] == "rg-comercial-prd" and lig["outro"] is None
    assert lig["contagens"] == {
        "web_app": 1,
        "vm": 0,
        "banco": 1,
        "aks": 0,
        "storage": 0,
        "recurso": 1,
    }
    pagina = cliente.get(f"{base}/objetos", params={"fonte": "azure", "objeto": "web_app"}).json()
    (obj,) = pagina["itens"]
    assert (obj["nome"], obj["ambiente"], obj["detalhe"]) == (
        "app-comercial",
        "prd",
        "Região brazilsouth · microsoft.web/sites",
    )
    errado = cliente.get(f"{base}/objetos", params={"fonte": "azure", "objeto": "tabela"})
    assert errado.status_code == 422 and "web_app" in errado.json()["detalhe"]
    assert cliente.get(base, params={"fonte": "illumio"}).status_code == 422
    csv_ = cliente.get(f"{base}/objetos.csv", params={"fonte": "azure"})
    assert 'filename="detalhes-azure.csv"' in csv_.headers["content-disposition"]
    # O Databricks do mesmo ativo continua vazio e com as contagens dele.
    assert cliente.get(base).json() == {"coletado_em": None, "ligacoes": []}


def test_ca465_coleta_mais_nova_substitui_o_login_e_a_mais_velha_nao_muda(
    cliente, csrf, area, sessao
):
    ativo = UUID(_ativo(cliente, csrf, area)["id"])
    novo = LoginDaColeta(periodo_dias=30, sucesso=5, falha=1, ultimo_login=date(2026, 12, 1))
    assert str(aplicar_login(sessao, ativo, novo, COLETA)) == "gravado"
    assert str(aplicar_login(sessao, ativo, novo, COLETA)) == "igual"
    velho = LoginDaColeta(periodo_dias=30, sucesso=99, falha=0)
    assert str(aplicar_login(sessao, ativo, velho, date(2026, 11, 1))) == "ignorado_mais_antigo"
    mais_novo = LoginDaColeta(ultimo_login=date(2026, 12, 20))
    assert str(aplicar_login(sessao, ativo, mais_novo, date(2026, 12, 21))) == "gravado"
    login = sessao.get(LoginDoAtivo, (ativo, "entra"))
    # A coleta nova substitui inteira: as contagens que ela não trouxe ficam sem informação.
    assert (login.sucesso, login.falha, login.ultimo_login, login.coletado_em) == (
        None,
        None,
        date(2026, 12, 20),
        date(2026, 12, 21),
    )
    assert login.pessoas_distintas is None
    # A troca fica no histórico, pelo gatilho.
    assert sessao.scalars(
        select(AtivoAuditoria.campo).where(
            AtivoAuditoria.ativo_id == ativo, AtivoAuditoria.tabela == "login_do_ativo"
        )
    ).all()


def test_ca464_ligacao_descartada_nao_volta(cliente, csrf, area, sessao):
    origem, destino = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    a = sessao.get(Ativo, UUID(origem["id"]))
    lig = _coleta(origem["id"], destino["id"]).ativos[origem["id"]].envia_para[destino["id"]]
    assert str(aplicar_ligacao(sessao, a, UUID(destino["id"]), lig, COLETA)) == "sugerida"
    ficha = _ficha(cliente, origem)
    (sugerida,) = ficha["dependencias"]["envia"]
    assert sugerida["a_confirmar"]
    r = cliente.post(
        f"/api/ativos/{origem['id']}/varredura/descarte",
        json={"versao": ficha["versao"], "itens": [{"alvo": "dependencia", "ref": sugerida["id"]}]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    depois = date(2026, 12, 20)
    assert str(aplicar_ligacao(sessao, a, UUID(destino["id"]), lig, depois)) == "ja_descartada"


def test_ca463_onde_roda_declarado_nao_e_sobrescrito(cliente, csrf, area, sessao):
    """Onde roda confirmado por gente diverge, não é trocado."""
    comercial, sap = _ativo(cliente, csrf, area, hospedagens=["onprem"]), _da_carga(sessao)
    a = sessao.get(Ativo, UUID(comercial["id"]))
    assert a.hospedagem_confirmada
    total = aplicar_coleta(sessao, _coleta(comercial["id"], sap["id"]), COLETA)
    assert total["hospedagem_divergencia_aberta"] == 1 and total["hospedagem_sugerida"] == 1
    assert sessao.scalars(
        select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id)
    ).all() == ["onprem"]
