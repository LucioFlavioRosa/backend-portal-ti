"""A migration 0021: as três respostas de produto digital viram uma, sem apagar as antigas."""

import json
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.test_conversoes_do_refinamento import _ativo, conexao  # noqa: F401

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0021_produto_digital_em_uma_pergunta.sql"
).read_text("utf-8")


def _com_produto(c, produto) -> str:  # noqa: F811
    a = _ativo(c)
    c.execute(
        text("update ativo set respostas_do_registro = cast(:r as jsonb) where id = :id"),
        {"r": json.dumps({"campo": "nao", "produto": produto}), "id": a},
    )
    return a


def _produto(c, a) -> dict:  # noqa: F811
    return c.scalar(
        text("select respostas_do_registro -> 'produto' from ativo where id = :id"), {"id": a}
    )


@pytest.mark.parametrize(
    ("antes", "nova"),
    [
        ({"po": "sim", "backlog": "sim", "metrica": "sim"}, "sim"),
        ({"po": "sim", "backlog": "nao", "metrica": "sim"}, "nao"),
        ({"po": "nao", "backlog": "nao", "metrica": "nao"}, "nao"),
    ],
)
def test_as_tres_respondidas_viram_uma_e_ficam_no_historico(conexao, antes, nova):  # noqa: F811
    a = _com_produto(conexao, antes)
    conexao.execute(text(MIGRATION))
    assert _produto(conexao, a) == {**antes, "produto": nova}


@pytest.mark.parametrize(
    "antes",
    [
        {},
        {"po": "sim", "backlog": "sim"},
        {"produto": "nao", "po": "sim", "backlog": "sim", "metrica": "sim"},
    ],
)
def test_incompleta_ou_ja_convertida_fica_como_esta(conexao, antes):  # noqa: F811
    a = _com_produto(conexao, antes)
    conexao.execute(text(MIGRATION))
    conexao.execute(text(MIGRATION))
    assert _produto(conexao, a) == antes
