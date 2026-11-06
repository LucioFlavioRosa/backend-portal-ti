"""C2 e I3: nome que parece tecnologia avisa e bloqueia; nome de ativo que cita linguagem, não."""

import json
from pathlib import Path

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.nome_do_ativo import (
    ItemDoCatalogo,
    conferir_identificacao,
    nome_normalizado,
    parece_tecnologia,
)

REFERENCIAS = Path(__file__).resolve().parents[1] / "docs/handoff/referencias"
TERMOS = tuple(json.loads((REFERENCIAS / "vocabularios.json").read_text("utf-8"))["TEC_GENERICAS"])
PALAVRAS = (
    "robô", "robo", "bot", "chatbot", "portal", "app", "aplicativo", "sistema", "painel",
    "dashboard", "fluxo", "automação", "integração", "serviço", "api", "site", "módulo",
    "relatório",
)


def achados(nome: str, *, catalogo=(), nomes_de_ativos=()) -> tuple[str, ...]:
    return parece_tecnologia(
        nome, termos=TERMOS, palavras=PALAVRAS, catalogo=catalogo, nomes_de_ativos=nomes_de_ativos
    )


@pytest.mark.parametrize(
    "nome", ["SQL Server 2019", "Windows Server 2022", "sql server", "Java 17"]
)
def test_termo_generico_parece_tecnologia(nome):
    assert achados(nome)


@pytest.mark.parametrize(
    "nome",
    [
        "Robô de cobrança em Python 3",
        "Portal Java do Cliente",
        "App Leitura 2024",
        "Oracle Field Services",
        "Sistema de Faturamento",
        "Automacao de contas 2",
        "Relatorio de java 8",
    ],
)
def test_nome_de_ativo_nao_e_tomado_por_tecnologia(nome):
    assert achados(nome) == ()


def test_nome_curto_demais_nao_e_avaliado():
    assert achados("ab") == ()


def test_nome_exato_de_ativo_existente_nao_e_tecnologia():
    assert achados("SQL Server 2019", nomes_de_ativos=("sql server 2019",)) == ()


def test_termo_no_meio_de_nome_curto_exige_digito():
    assert achados("Meu Java legado") == ()
    assert achados("Meu Java 8 legado") == ("java",)


def test_termo_no_meio_de_nome_longo_nao_conta():
    assert achados("Controle geral de contratos java 8 da unidade") == ()


def test_catalogo_vence_o_termo_generico_e_devolve_ate_quatro():
    catalogo = tuple(
        ItemDoCatalogo(produto="Java", nome=f"Java {v}") for v in (8, 11, 17, 21, 25)
    )
    assert achados("Java 17", catalogo=catalogo) == ("Java 8", "Java 11", "Java 17", "Java 21")


def test_nome_curto_que_contem_o_produto_do_catalogo():
    catalogo = (ItemDoCatalogo(produto="Elastic Stack", nome="Elastic Stack 8"),)
    assert achados("Elastic Stack da unidade", catalogo=catalogo) == ("Elastic Stack 8",)


def test_trecho_do_nome_do_catalogo_tambem_conta():
    catalogo = (ItemDoCatalogo(produto="Elastic Stack", nome="Elastic Stack 8"),)
    assert achados("elastic", catalogo=catalogo) == ("Elastic Stack 8",)


def test_palavra_de_ativo_so_vale_inteira():
    assert achados("Appian 22") == (), "`app` dentro de outra palavra não faz dele um ativo"
    assert achados("App Java 8") == ()


@pytest.mark.parametrize(
    ("bruto", "normalizado"),
    [
        ("  Sistema   de  Água ", "sistema de agua"),
        ("AÇÃO", "acao"),
        ("já-existe", "ja-existe"),
        (None, ""),
    ],
)
def test_nome_normalizado(bruto, normalizado):
    assert nome_normalizado(bruto) == normalizado


@pytest.mark.parametrize(
    ("nome", "descricao"),
    [("a", "descrição boa"), ("Nome", "abcd"), ("  ", "descrição boa"), ("Nome", "    ")],
)
def test_identificacao_exige_nome_e_descricao(nome, descricao):
    with pytest.raises(RegraViolada, match="Preencha nome"):
        conferir_identificacao(nome, descricao)


def test_nome_de_160_caracteres_e_aceito_e_201_nao():
    conferir_identificacao("x" * 160, "descrição boa")
    conferir_identificacao("x" * 200, "descrição boa")
    with pytest.raises(RegraViolada):
        conferir_identificacao("x" * 201, "descrição boa")


def test_html_no_nome_e_so_texto():
    nome = "<img src=x onerror=alert(1)>"
    conferir_identificacao(nome, "descrição boa")
    assert nome_normalizado(nome) == nome
