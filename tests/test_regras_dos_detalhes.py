"""Detalhes da varredura (D1): as regras do domínio, sem banco."""

from collections import Counter
from datetime import date

import pytest

from app.dominio.detalhes_da_varredura import (
    LigacaoComAPlataforma,
    Resultado,
    contagens,
    dado_pessoal,
    decidir,
    ler_linha,
    ligacoes_com_a_plataforma,
    storage,
    texto_do_evento,
)
from app.dominio.erros import RegraViolada

_COLETA = date(2026, 11, 4)


@pytest.mark.parametrize(
    "objetos,esperadas",
    [
        ([], []),
        # CA-1: o sentido vem dos detalhes; o schema não entra na conta.
        (
            [("schema", "leitura"), ("tabela", "leitura"), ("job", "leitura")],
            [LigacaoComAPlataforma(True, "1 job, 1 tabela de leitura na coleta de 04/11/2026")],
        ),
        (
            [("view", "escrita"), ("tabela", "escrita"), ("tabela", "escrita")],
            [LigacaoComAPlataforma(False, "2 tabelas, 1 view de escrita na coleta de 04/11/2026")],
        ),
        (
            [("tabela", "leitura_e_escrita"), ("tabela", None)],
            [
                LigacaoComAPlataforma(True, "1 tabela de leitura na coleta de 04/11/2026"),
                LigacaoComAPlataforma(False, "1 tabela de escrita na coleta de 04/11/2026"),
            ],
        ),
        # Sem nenhum sentido, a leitura: da plataforma para o ativo.
        (
            [("tabela", None), ("tabela", None), ("schema", None)],
            [LigacaoComAPlataforma(True, "2 tabelas na coleta de 04/11/2026")],
        ),
        ([("schema", None)], [LigacaoComAPlataforma(True, "1 schema na coleta de 04/11/2026")]),
    ],
)
def test_ca1_ligacoes_com_a_plataforma_pelo_sentido(objetos, esperadas):
    assert ligacoes_com_a_plataforma(Counter(objetos), _COLETA) == esperadas

LINHA = {
    "ativo": "4mdg",
    "outro": "databricks",
    "ligacao": "4MDG → Databricks",
    "objeto": "tabela",
    "schema": "bronze.4mdg",
    "nome": "bronze.4mdg.4mdg_101",
    "ambiente": "prd",
    "atualizado_ou_executado_em": "2026-10-03",
    "execucoes_90d": "",
    "ultimo_resultado": "",
    "acessos_90d": "1607",
    "pessoas_90d": "2",
    "servicos_90d": "0",
    "detalhe": "MANAGED · DELTA",
    "fonte": "databricks",
    "coletado_em": "2026-11-04",
}


def _linha(**ajuste):
    return {**LINHA, **ajuste}


def test_le_a_linha_do_conciliador():
    o = ler_linha(LINHA)
    assert (o.ativo, o.outro, o.objeto, o.schema_pai) == (
        "4mdg",
        "databricks",
        "tabela",
        "bronze.4mdg",
    )
    assert (o.acessos_90d, o.pessoas_90d, o.servicos_90d, o.execucoes_90d) == (1607, 2, 0, None)
    assert (o.coletado_em, o.atualizado_ou_executado_em) == (date(2026, 11, 4), date(2026, 10, 3))


@pytest.mark.parametrize(
    ("campo", "valor", "trecho"),
    [
        ("objeto", "funcao", "objeto"),
        ("ambiente", "hml", "ambiente"),
        ("fonte", "azure", "fonte"),
        ("acessos_90d", "-1", "acessos_90d"),
        ("acessos_90d", "1.5", "acessos_90d"),
        ("acessos_90d", "2147483648", "acessos_90d"),
        ("acessos_90d", "²", "acessos_90d"),
        ("coletado_em", "04/11/2026", "AAAA-MM-DD"),
        ("atualizado_ou_executado_em", "ontem", "AAAA-MM-DD"),
        ("ativo", "", "ativo"),
        ("nome", "", "nome"),
        ("ligacao", "ab", "ligação"),
    ],
)
def test_valores_fora_da_regra(campo, valor, trecho):
    with pytest.raises(RegraViolada, match=trecho):
        ler_linha(_linha(**{campo: valor}))


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("detalhe", "dono: fulano.silva@empresa.com.br"),
        ("nome", "servidor_10.12.0.4"),
        ("detalhe", "origem 10.12.0.4"),
        ("detalhe", "Servidor 192.0.2.10."),
        ("nome", "host.10.0.0.1"),
    ],
)
def test_email_ou_ip_rejeita_a_linha(campo, valor):
    """Cenário 5."""
    with pytest.raises(RegraViolada, match="e-mail|IP"):
        ler_linha(_linha(**{campo: valor}))


def test_textos_longos_rejeitam():
    with pytest.raises(RegraViolada, match="300"):
        ler_linha(_linha(detalhe="x" * 301))
    with pytest.raises(RegraViolada, match="500"):
        ler_linha(_linha(nome="x" * 501))


def test_decidir_a_coleta():
    """Cenários 2, 3 e 4."""
    quatro, vinte, um = date(2026, 11, 4), date(2026, 11, 20), date(2026, 11, 1)
    assert decidir(None, quatro, igual=False) is Resultado.GRAVADO
    assert decidir(quatro, quatro, igual=True) is Resultado.IGUAL
    assert decidir(quatro, vinte, igual=False) is Resultado.GRAVADO
    assert decidir(quatro, um, igual=False) is Resultado.IGNORADO
    # Mesma data com outro conteúdo: a coleta foi gerada de novo e substitui (P69).
    assert decidir(quatro, quatro, igual=False) is Resultado.GRAVADO


def test_contagens_e_evento():
    c = contagens(["schema", "schema", "tabela", "catalogo", "tabela", "tabela"])
    assert c == {
        "catalogo": 1,
        "schema": 2,
        "tabela": 3,
        "view": 0,
        "job": 0,
        "pipeline": 0,
        "conexao": 0,
        "volume": 0,
    }
    assert (
        texto_do_evento(date(2026, 11, 4), c)
        == "Detalhes do Databricks atualizados (coleta de 04/11/2026: 2 schemas, 3 tabelas)"
    )
    um = contagens(["schema", "tabela", "job"])
    assert texto_do_evento(date(2026, 11, 4), um) == (
        "Detalhes do Databricks atualizados (coleta de 04/11/2026: 1 schema, 1 tabela, 1 job)"
    )


def test_dado_pessoal_e_storage_saem_do_detalhe():
    assert dado_pessoal("MANAGED · DELTA · dado pessoal (tag pii)")
    assert not dado_pessoal("MANAGED · DELTA")
    assert storage("EXTERNAL · storage aegeaprddlsbi/deltalake") == "aegeaprddlsbi/deltalake"
    assert storage("MANAGED · DELTA") is None
