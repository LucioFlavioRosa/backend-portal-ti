"""Casamento prévio entre as fontes, com banco: do envio em partes à pergunta da ficha.

CA-1 (identidade gerenciada), CA-2 (schemas do aplicativo), CA-3 (largura), CA-4 (descartado
não volta, nada entra sem confirmar) e CA-5 (nenhum dado pessoal guardado nem mostrado). Arquivos
sintéticos com o cabeçalho dos reais; nomes, GUIDs e e-mails inventados.
"""

# ruff: noqa: F401, F811

from __future__ import annotations

import json
from uuid import UUID

from sqlalchemy import select

from app.banco.tabelas_ativos import AtivoIdentificador, ResultadoDaImportacao
from app.casos_de_uso.casar_com_ativos import sugerir_identificador
from app.dominio.casamento_da_varredura import Casamento, ChaveTecnica, ResultadoDoCasamento
from app.dominio.leitor_de_varredura import GRUPO_DO_GRAFO
from tests.test_aplicar_varredura_azure_entra import (
    COLETA,
    _da_carga,
    _ficha,
    _identificar,
    _importar,
    _simular,
)
from tests.test_casamento_com_ativos import _decidir
from tests.test_coleta_databricks import _arquivo, _uso
from tests.test_importacao_bruta import URL
from tests.test_leitores_azure_entra import PRINCIPAIS, RECURSOS
from tests.test_manter_dependencias import _cache_limpo, area, cliente, csrf, sessao

APP_MI = "a1b2c3d4-0000-4000-8000-00000000c0de"
APP_DADOS = "d4c3b2a1-0000-4000-8000-0000000dad05"
PESSOA = "fulana.exemplo@empresa-ficticia.com.br"
_CABECALHO_RECURSOS = RECURSOS.split("\r\n", 1)[0]
_CABECALHO_PRINCIPAIS = PRINCIPAIS.split("\r\n", 1)[0]


def _recursos(*linhas: tuple[str, str, str]) -> str:
    corpo = "".join(
        f'"/x/{n}";"{n}";"Microsoft.Web/sites";"functionapp";"brazilsouth";"{rg}";"s1";"";"";'
        f'"True";"";"{tag}";"{PESSOA}";"";"1";"{{}}"\r\n'
        for n, rg, tag in linhas
    )
    return f"{_CABECALHO_RECURSOS}\r\n{corpo}"


def _principais(*linhas: tuple[str, str, str]) -> str:
    corpo = "".join(
        f'"o-{app}";"{app}";"{nome}";"{tipo}";"True";"False";"";"";"";"";"";"";"";"";"";'
        f'"";"";"0";"";"0";"";"";"dono: {PESSOA}"\r\n'
        for app, nome, tipo in linhas
    )
    return f"{_CABECALHO_PRINCIPAIS}\r\n{corpo}"


AZURE = ("az_recursos_todos.csv", _recursos(("func-exemplo", "rg-exemplo", "EXEMPLO")))
ENTRA = (
    "entra_service_principals.csv",
    _principais((APP_MI, "func-exemplo", "ManagedIdentity")),
)


def _uso_do_aplicativo(*schemas: str) -> tuple[str, str]:
    linhas = [_uso(f"{s}.tabela", APP_DADOS, "SELECT", 3) for s in schemas]
    linhas.append(_uso(f"{schemas[0]}.tabela", PESSOA, "SELECT", 9))
    return "dbx_uso_tabelas_90d.csv", _arquivo("dbx_uso_tabelas_90d", *linhas).decode()


def _sugestoes(cliente, ativo) -> list[dict]:
    return _ficha(cliente, ativo)["sugestoes_de_identificador"]


def _area_da_importacao(sessao, iid: str) -> list[ResultadoDaImportacao]:
    return list(
        sessao.scalars(
            select(ResultadoDaImportacao).where(ResultadoDaImportacao.importacao_id == UUID(iid))
        )
    )


def test_ca1_tag_confirmada_sugere_o_aplicativo_da_identidade_gerenciada(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("azure_tag_aplicacao", "EXEMPLO"))
    # O Entra ID antes da Azure: a ordem dos arquivos não importa, o grafo é montado ao aplicar.
    _importar(cliente, csrf, ENTRA, AZURE)
    por_valor = {s["valor"]: s for s in _sugestoes(cliente, ativo)}
    app = por_valor[APP_MI]
    assert (app["tipo"], app["motivo"], app["semelhanca"], app["fonte"]) == (
        "entra_app_id", "ligacao_entre_fontes", None, "entra"
    )
    assert app["coletado_em"] == COLETA.isoformat()
    assert app["texto"] == (
        "A varredura do Entra ID achou o aplicativo “func-exemplo”, identidade gerenciada do "
        "recurso “func-exemplo” da Azure, que já é deste ativo. É ele?"
    )
    assert por_valor["rg-exemplo"]["texto"] == (
        "A varredura da Azure achou o grupo de recursos “rg-exemplo”, grupo do recurso "
        "“func-exemplo” da Azure, que já é deste ativo. É ele?"
    )


def test_ca1_grupo_confirmado_tambem_sugere(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("azure_grupo_de_recursos", "rg-exemplo"))
    _importar(cliente, csrf, AZURE, ENTRA)
    assert {(s["tipo"], s["valor"]) for s in _sugestoes(cliente, ativo)} == {
        ("entra_app_id", APP_MI),
        ("azure_tag_aplicacao", "EXEMPLO"),
    }


def test_ca2_aplicativo_confirmado_sugere_os_schemas_que_ele_usa(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa", "cat.beta", "cat.gama"))
    sugestoes = _sugestoes(cliente, ativo)
    assert {s["valor"] for s in sugestoes} == {"cat.alfa", "cat.beta", "cat.gama"}
    alfa = next(s for s in sugestoes if s["valor"] == "cat.alfa")
    assert (alfa["tipo"], alfa["fonte"], alfa["motivo"]) == (
        "databricks_schema", "databricks", "ligacao_entre_fontes"
    )
    assert alfa["texto"] == (
        "A varredura do Databricks achou o schema “cat.alfa”, usado pelo aplicativo "
        f"“{APP_DADOS}” do Entra ID, que já é deste ativo. É ele?"
    )


def test_ca3_schema_de_catalogo_de_outro_ativo_nao_e_sugerido(cliente, csrf, area, sessao):
    ativo, dono_do_catalogo = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _identificar(sessao, dono_do_catalogo, ("databricks_catalogo", "outro"))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa", "outro.beta"))
    assert [s["valor"] for s in _sugestoes(cliente, ativo)] == ["cat.alfa"]


def test_ca3_aplicativo_com_mais_de_5_schemas_nao_sugere(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo(*(f"cat.s{i}" for i in range(6))))
    assert _sugestoes(cliente, ativo) == []


def test_ca4_descartada_nao_volta_e_nada_entra_sem_confirmar(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("azure_tag_aplicacao", "EXEMPLO"))
    _importar(cliente, csrf, AZURE, ENTRA)
    # Nada entrou no ativo: só a tag que já estava.
    assert sessao.scalars(
        select(AtivoIdentificador.valor).where(AtivoIdentificador.ativo_id == UUID(ativo["id"]))
    ).all() == ["EXEMPLO"]
    ficha = _ficha(cliente, ativo)
    app = next(s for s in ficha["sugestoes_de_identificador"] if s["valor"] == APP_MI)
    r = _decidir(cliente, csrf, ficha, app["id"], "descarte")
    assert r.status_code == 200, r.text
    _importar(cliente, csrf, AZURE, ENTRA)
    assert APP_MI not in {s["valor"] for s in _sugestoes(cliente, ativo)}
    # Confirmada, a sugestão vira identificador; só então.
    ficha = _ficha(cliente, ativo)
    [grupo] = ficha["sugestoes_de_identificador"]
    assert _decidir(cliente, csrf, ficha, grupo["id"]).status_code == 200
    assert ("azure_grupo_de_recursos", "rg-exemplo") in {
        (i["tipo"], i["valor"]) for i in _ficha(cliente, ativo)["identificadores"]
    }


def test_ca4_a_ligacao_vem_antes_do_nome_parecido(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("azure_tag_aplicacao", "EXEMPLO"))
    parecido = Casamento(
        ResultadoDoCasamento.POR_NOME_PARECIDO,
        ativo_id=UUID(ativo["id"]),
        semelhanca=0.9,
        sugestao=ChaveTecnica("entra_app_id", APP_DADOS),
        nome_na_varredura=ativo["nome"],
    )
    sugerir_identificador(sessao, parecido, fonte="entra", coletado_em=COLETA)
    _importar(cliente, csrf, AZURE, ENTRA)
    motivos = [(s["motivo"], s["semelhanca"]) for s in _sugestoes(cliente, ativo)]
    assert motivos == [("ligacao_entre_fontes", None)] * 2 + [("nome_parecido", 0.9)]


def test_ca5_o_grafo_guarda_so_nomes_de_sistema_e_some_ao_aplicar(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    simulada = _simular(cliente, csrf, AZURE, ENTRA, _uso_do_aplicativo("cat.alfa"))
    area_ = _area_da_importacao(sessao, simulada["id"])
    grafo = [r for r in area_ if r.grupo == GRUPO_DO_GRAFO]
    assert grafo and all(r.ativo_id is None for r in grafo)
    # Só o grafo fica sem ativo.
    assert all(r.ativo_id is not None for r in area_ if r.grupo != GRUPO_DO_GRAFO)
    guardado = json.dumps([[r.chave, r.contagens] for r in area_])
    assert PESSOA not in guardado and "@" not in guardado and "fulana" not in guardado
    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert _area_da_importacao(sessao, simulada["id"]) == []
    sugestoes = json.dumps(_sugestoes(cliente, ativo))
    assert PESSOA not in sugestoes and "fulana" not in sugestoes
