"""CA-287: o nome da consultoria não aparece no código, nas respostas nem nos valores do banco.

As migrations aplicadas ficam fora da varredura do código: não se editam, e a 0049 precisa
citar o valor antigo para mapeá-lo.
"""

import re
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from tests.test_e2e_postgres import URL

RAIZ = Path(__file__).resolve().parents[1]
MIGRATIONS = RAIZ / "app/banco/migrations"
MIGRATIONS_DA_AEGEA = RAIZ / "app/banco/migrations_aegea"
_0049 = (MIGRATIONS / "0049_sem_o_nome_da_consultoria.sql").read_text("utf-8")
PALAVRA = re.compile("peers", re.IGNORECASE)

_engine = create_engine(URL, pool_pre_ping=True)


@pytest.fixture
def conexao():
    c = _engine.connect()
    t = c.begin()
    yield c
    t.rollback()
    c.close()


def _arquivos_de_codigo():
    for caminho in sorted((RAIZ / "app").rglob("*")):
        if caminho.is_file() and caminho.suffix in {".py", ".sql", ".json", ".txt", ".md"}:
            # Migration aplicada é histórico: não se edita, nem as cópias da Aegea.
            if MIGRATIONS not in caminho.parents and MIGRATIONS_DA_AEGEA not in caminho.parents:
                yield caminho


def test_ca287_o_codigo_do_back_nao_cita_a_consultoria():
    achados = [
        f"{c.relative_to(RAIZ)}:{n}"
        for c in _arquivos_de_codigo()
        for n, linha in enumerate(c.read_text("utf-8").splitlines(), start=1)
        if PALAVRA.search(linha)
    ]
    assert achados == []


def test_ca287_os_documentos_de_especificacao_nao_citam_a_consultoria():
    achados = [
        f"{c.relative_to(RAIZ)}:{n}"
        for c in sorted((RAIZ / "docs/handoff").rglob("*"))
        if c.is_file() and c.suffix in {".md", ".json", ".js"}
        for n, linha in enumerate(c.read_text("utf-8").splitlines(), start=1)
        if PALAVRA.search(linha)
    ]
    assert achados == []


def test_ca287_o_banco_migrado_nao_guarda_a_palavra_no_glossario(conexao):
    termos = conexao.execute(
        text(
            "select codigo from termo_do_glossario "
            "where concat_ws(' ', codigo, rotulo, termo, definicao, descricao) ~* 'peers'"
        )
    ).all()
    assert termos == []
    proposta = conexao.execute(
        text("select rotulo, definicao from termo_do_glossario where codigo = 'proposta'")
    ).one()
    assert proposta.rotulo == "Proposta"


def _tecnologia(conexao, fonte: str) -> str:
    id = str(uuid4())
    conexao.execute(
        text(
            "insert into tecnologia (id, tipo, produto, versao, chave_normalizada, fonte_da_data, "
            "radar, radar_fonte) values (:id, 'banco', :p, '1', :c, 'teste', 'manter', :f)"
        ),
        {"id": id, "p": f"Produto {id[:8]}", "c": f"produto-{id}", "f": fonte},
    )
    return id


def test_ca287_a_0049_mapeia_a_proposta_antiga_e_nao_toca_na_decisao(conexao):
    proposta = _tecnologia(conexao, "Proposta Peers")
    decidida = _tecnologia(conexao, "Comitê de Arquitetura")

    conexao.exec_driver_sql(_0049)
    conexao.exec_driver_sql(_0049)  # rodar de novo não muda nada

    fonte = "select radar_fonte from tecnologia where id = :id"
    assert conexao.scalar(text(fonte), {"id": proposta}) == "Proposta"
    assert conexao.scalar(text(fonte), {"id": decidida}) == "Comitê de Arquitetura"


def test_ca287_a_0049_troca_so_o_trecho_do_glossario_que_cita_a_consultoria(conexao):
    antigo = "Peers"
    conexao.execute(
        text(
            "update termo_do_glossario set definicao = :d where codigo = 'fila-de-classificacao'"
        ),
        {"d": f"Texto mantido. A {antigo} confirma e conclui. Outro trecho mantido."},
    )
    conexao.execute(
        text(
            "update termo_do_glossario set codigo = 'proposta-peers', rotulo = :r, termo = :r, "
            "definicao = :d where codigo = 'proposta'"
        ),
        {"r": f"Proposta {antigo}", "d": f"Valor sugerido pela {antigo}. Texto mantido."},
    )

    conexao.exec_driver_sql(_0049)
    conexao.exec_driver_sql(_0049)

    termos = dict(
        conexao.execute(
            text(
                "select codigo, termo || ' | ' || definicao from termo_do_glossario "
                "where codigo in ('fila-de-classificacao', 'proposta')"
            )
        ).all()
    )
    assert termos == {
        "fila-de-classificacao": "Fila de classificação | Texto mantido. Quem edita o ativo "
        "confirma e conclui. Outro trecho mantido.",
        "proposta": "Proposta | Valor sugerido pelo portal. Texto mantido.",
    }