"""Aplicar a coleta da Azure e do Entra ID (varreduras brutas, etapa 3), com banco.

Pelo envio em partes da 1A, de ponta a ponta: criar, enviar, simular e aplicar. Arquivos
sintéticos (os de `test_leitores_azure_entra`): host, IP, e-mail e dono nas colunas proibidas,
procurados depois no que ficou gravado do ativo e na ficha.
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
    AtivoIdentificador,
    Dependencia,
    DetalheDaVarredura,
    LoginDoAtivo,
    ResultadoDaImportacao,
    UsoPorFonte,
)
from app.casos_de_uso.aplicadores_da_varredura import Resultado as LinhaDaArea
from app.casos_de_uso.aplicar_varredura_azure_entra import (
    aplicar_grupo_de_ligacoes,
    aplicar_grupo_de_uso,
    aplicar_login,
)
from app.dominio.identificadores import normalizar
from app.dominio.login import LoginDaColeta
from tests import apoio_de_ativos as apoio
from tests.test_importacao_bruta import URL, _criar, _entrada, _enviar, _enviar_tudo
from tests.test_leitores_azure_entra import (
    APPINSIGHTS,
    GUID_A,
    PRINCIPAIS,
    PROIBIDOS,
    RECURSOS,
    SIGNINS,
    ULTIMA,
    VMS,
)
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

COLETA = date(2026, 12, 9)
EVIDENCIA = "App Insights: 1.234 chamadas, 5 falhas em 30 dias"
#: Na ordem em que a tela envia: recursos e aplicativos antes de ligações e logins.
TODOS = (
    ("az_recursos_todos.csv", RECURSOS),
    ("az_vms.csv", VMS),
    ("entra_service_principals.csv", PRINCIPAIS),
    ("az_appinsights_dependencias_30d.csv", APPINSIGHTS),
    ("entra_signins_por_aplicacao_30d.csv", SIGNINS),
    ("entra_sp_ultima_atividade.csv", ULTIMA),
)


def _identificar(sessao, ativo: dict, *chaves: tuple[str, str]) -> None:
    for tipo, valor in chaves:
        sessao.add(
            AtivoIdentificador(
                ativo_id=UUID(ativo["id"]),
                tipo=tipo,
                valor=valor,
                valor_normalizado=normalizar(valor),
            )
        )
    sessao.flush()


def _da_carga(sessao) -> dict:
    """Um ativo como os da carga: sem onde roda declarado, para a sugestão entrar."""
    return apoio.registrar_como_carga(sessao)


def _comercial_e_sap(sessao, comercial: dict | None = None) -> tuple[dict, dict]:
    """O comercial (tag SCAE, grupo de recursos, aplicativo) e o SAP (tag SAP)."""
    comercial = comercial or _da_carga(sessao)
    sap = _da_carga(sessao)
    _identificar(
        sessao,
        comercial,
        ("azure_tag_aplicacao", "SCAE"),
        ("azure_grupo_de_recursos", "rg-comercial-prd"),
        ("entra_app_id", GUID_A),
    )
    _identificar(sessao, sap, ("azure_tag_aplicacao", "SAP"))
    return comercial, sap


def _simular(cliente, csrf, *arquivos: tuple[str, str]) -> dict:
    imp = _criar(cliente, csrf, *(_entrada(n, c.encode()) for n, c in arquivos),
                 coletado_em=COLETA.isoformat())
    assert imp.status_code == 201, imp.text
    imp = imp.json()
    for (_, conteudo), arquivo in zip(arquivos, imp["arquivos"], strict=True):
        _enviar_tudo(cliente, csrf, imp["id"], arquivo["id"], conteudo.encode())
    return cliente.get(f"{URL}/{imp['id']}").json()


def _importar(cliente, csrf, *arquivos: tuple[str, str]) -> dict:
    simulada = _simular(cliente, csrf, *arquivos)
    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def _ficha(cliente, ativo):
    r = cliente.get(f"/api/ativos/{ativo['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def test_ca463_ca464_ca465_ca466_importar_grava_detalhes_onde_roda_ligacao_login_e_uso(
    cliente, csrf, area, sessao
):
    comercial, sap = _comercial_e_sap(sessao)
    simulada = _simular(cliente, csrf, *TODOS)
    por_arquivo = {a["nome"]: a for a in simulada["simulacao"]["por_arquivo"]}
    assert por_arquivo["az_recursos_todos.csv"]["casadas"] == 3
    assert por_arquivo["entra_signins_por_aplicacao_30d.csv"]["casadas"] == 1
    assert por_arquivo["entra_signins_por_aplicacao_30d.csv"]["sem_correspondencia"] == 1
    # Nada de linha sem par na área: só o casado, sem host, IP nem e-mail.
    area_ = json.dumps(
        [
            [r.grupo, r.chave, r.contagens]
            for r in sessao.scalars(
                select(ResultadoDaImportacao).where(
                    ResultadoDaImportacao.importacao_id == UUID(simulada["id"])
                )
            )
        ]
    )
    assert not [p for p in PROIBIDOS if p.lower() in area_.lower()]

    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text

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
    assert dep.varredura_evidencia == EVIDENCIA

    # Uso por fonte: o Entra (login com sucesso) e a Azure (chamadas) dizem "sim".
    usos = {
        (str(u.ativo_id), u.fonte): (u.com_atividade_90d, u.acessos)
        for u in sessao.scalars(
            select(UsoPorFonte).where(UsoPorFonte.ativo_id.in_([a.id, UUID(sap["id"])]))
        )
    }
    assert usos == {
        (comercial["id"], "entra"): (True, 1234),
        # A chamada ao alvo sem ativo também conta: quem chamou estava em uso.
        (comercial["id"], "azure"): (True, 1241),
        (sap["id"], "azure"): (True, 1234),
    }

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


def test_ca464_ligacao_e_login_por_nome_esperam_o_arquivo_que_casa_o_nome(
    cliente, csrf, area, sessao
):
    _comercial_e_sap(sessao)
    arquivos = (("az_recursos_todos.csv", RECURSOS), ("az_appinsights_dependencias_30d.csv",
                                                      APPINSIGHTS))
    imp = _criar(cliente, csrf, *(_entrada(n, c.encode()) for n, c in arquivos),
                 coletado_em=COLETA.isoformat()).json()
    recursos, ligacoes = imp["arquivos"]
    cedo = _enviar(cliente, csrf, imp["id"], ligacoes["id"], 1, APPINSIGHTS.encode())
    assert cedo.status_code == 409
    assert cedo.json()["detalhe"] == (
        "Envie antes o arquivo az_recursos_todos.csv: este depende dele."
    )
    assert cedo.json()["proxima_parte"] == 1
    _enviar_tudo(cliente, csrf, imp["id"], recursos["id"], RECURSOS.encode())
    _enviar_tudo(cliente, csrf, imp["id"], ligacoes["id"], APPINSIGHTS.encode())


def test_ca464_sem_o_arquivo_de_recursos_a_ligacao_por_nome_nao_casa(
    cliente, csrf, area, sessao
):
    _comercial_e_sap(sessao)
    simulada = _simular(cliente, csrf, ("az_appinsights_dependencias_30d.csv", APPINSIGHTS))
    (arquivo,) = simulada["simulacao"]["por_arquivo"]
    assert arquivo["casadas"] == 0 and arquivo["sem_correspondencia"] > 0


def test_ca464_nome_de_recurso_de_dois_ativos_e_compartilhado(cliente, csrf, area, sessao):
    comercial, sap = _comercial_e_sap(sessao)
    # O mesmo nome de VM nos dois ativos (grupos diferentes): a ligação não escolhe um.
    vm_do_comercial = VMS.replace('"rg-sap"', '"rg-comercial-prd"').replace("SAP", "SCAE")
    simulada = _simular(
        cliente,
        csrf,
        ("az_vms.csv", VMS),
        ("az_vms_comercial.csv", vm_do_comercial),
        ("az_appinsights_dependencias_30d.csv", APPINSIGHTS),
    )
    ligacoes = simulada["simulacao"]["por_arquivo"][2]
    assert ligacoes["compartilhadas"] >= 1


def test_ca463_detalhes_da_azure_pela_api_com_filtro_e_csv(cliente, csrf, area, sessao):
    comercial, _ = _comercial_e_sap(sessao, _ativo(cliente, csrf, area))
    _importar(cliente, csrf, ("az_recursos_todos.csv", RECURSOS))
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


def test_ca466_ultimo_login_antigo_diz_nao_e_so_ele(cliente, csrf, area, sessao):
    comercial, _ = _comercial_e_sap(sessao)
    antigo = ULTIMA.replace("2026-12-08T10:22:33Z", "2026-08-01T00:00:00Z")
    _importar(cliente, csrf, ("entra_sp_ultima_atividade.csv", antigo))
    uso = sessao.get(UsoPorFonte, (UUID(comercial["id"]), "entra"))
    assert (uso.com_atividade_90d, uso.acessos) == (False, None)
    login = sessao.get(LoginDoAtivo, (UUID(comercial["id"]), "entra"))
    assert (login.sucesso, login.ultimo_login) == (None, date(2026, 8, 1))


def test_ca466_trinta_dias_sem_sucesso_nao_dizem_nao(cliente, csrf, area, sessao):
    comercial, _ = _comercial_e_sap(sessao)
    sem_sucesso = SIGNINS.replace('"1.234";"12"', '"0";"12"')
    _importar(
        cliente,
        csrf,
        ("entra_service_principals.csv", PRINCIPAIS),
        ("entra_signins_por_aplicacao_30d.csv", sem_sucesso),
    )
    assert sessao.get(UsoPorFonte, (UUID(comercial["id"]), "entra")) is None
    login = sessao.get(LoginDoAtivo, (UUID(comercial["id"]), "entra"))
    assert (login.sucesso, login.falha) == (0, 12)


def test_ca464_ligacao_descartada_nao_volta(cliente, csrf, area, sessao):
    origem, destino = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)

    def ligar(em: date) -> dict[str, int]:
        linha = LinhaDaArea(
            UUID(origem["id"]), "par", UUID(destino["id"]), "azure", em, {"chamadas": 1234}
        )
        return aplicar_grupo_de_ligacoes(sessao, [linha])

    assert ligar(COLETA) == {"ligacoes_sugerida": 1}
    ficha = _ficha(cliente, origem)
    (sugerida,) = ficha["dependencias"]["envia"]
    assert sugerida["a_confirmar"]
    r = cliente.post(
        f"/api/ativos/{origem['id']}/varredura/descarte",
        json={"versao": ficha["versao"], "itens": [{"alvo": "dependencia", "ref": sugerida["id"]}]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert ligar(date(2026, 12, 20)) == {"ligacoes_ja_descartada": 1}


def test_ca463_onde_roda_declarado_nao_e_sobrescrito(cliente, csrf, area, sessao):
    """Onde roda confirmado por gente diverge, não é trocado."""
    comercial, _ = _comercial_e_sap(sessao, _ativo(cliente, csrf, area, hospedagens=["onprem"]))
    a = sessao.get(Ativo, UUID(comercial["id"]))
    assert a.hospedagem_confirmada
    aplicada = _importar(cliente, csrf, ("az_recursos_todos.csv", RECURSOS), ("az_vms.csv", VMS))
    por_grupo = aplicada["aplicacao"]["por_grupo"]["recurso_azure"]
    assert por_grupo["hospedagem_divergencia_aberta"] == 1
    assert por_grupo["hospedagem_sugerida"] == 1
    assert sessao.scalars(
        select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id)
    ).all() == ["onprem"]


def test_ca466_chamadas_feitas_e_recebidas_somam(cliente, csrf, area, sessao):
    ativo = UUID(_ativo(cliente, csrf, area)["id"])
    linhas = [
        LinhaDaArea(ativo, chave, None, "azure", COLETA, {"chamadas": n})
        for chave, n in (("chamou", 100), ("foi_chamado", 80))
    ]
    assert aplicar_grupo_de_uso(sessao, linhas) == {"uso_sugerida": 1}
    uso = sessao.get(UsoPorFonte, (ativo, "azure"))
    assert (uso.com_atividade_90d, uso.acessos, uso.coletado_em) == (True, 180, COLETA)


def test_ca466_chamada_dentro_do_mesmo_ativo_nao_conta_duas_vezes(cliente, csrf, area, sessao):
    # O comercial é dono também da VM do SAP: a chamada do App Insights fica dentro dele.
    comercial = _da_carga(sessao)
    _identificar(
        sessao,
        comercial,
        ("azure_tag_aplicacao", "SCAE"),
        ("azure_tag_aplicacao", "SAP"),
        ("azure_grupo_de_recursos", "rg-comercial-prd"),
    )
    _importar(
        cliente,
        csrf,
        ("az_recursos_todos.csv", RECURSOS),
        ("az_vms.csv", VMS),
        ("az_appinsights_dependencias_30d.csv", APPINSIGHTS),
    )
    uso = sessao.get(UsoPorFonte, (UUID(comercial["id"]), "azure"), populate_existing=True)
    # 1.234 para a VM (dentro do ativo, uma vez) e 7 para um alvo sem ativo.
    assert (uso.com_atividade_90d, uso.acessos) == (True, 1241)


def test_ca464_ca465_arquivos_da_mesma_fonte_com_datas_diferentes_sao_recusados(cliente, csrf):
    r = _criar(
        cliente,
        csrf,
        _entrada("az_recursos_todos.csv", RECURSOS.encode()),
        _entrada("az_vms.csv", VMS.encode(), coletado_em="2026-12-01"),
        _entrada("entra_service_principals.csv", PRINCIPAIS.encode()),
        coletado_em=COLETA.isoformat(),
    )
    assert r.status_code == 422, r.text
    assert "az_vms.csv" in r.text and "mesma coleta" in r.text
