"""Prepara o banco de teste. Sem banco, os módulos pulam, ou falham se ele for exigido."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

SERVIDOR = os.environ.get(
    "BANCO_URL_TESTE",
    "postgresql+psycopg2://postgres:postgres@localhost:5434/painel_tecnologia",
)
BANCO_DE_TESTE = "painel_tecnologia_teste"
#: `MIGRATIONS_DE_TESTE=migrations_aegea` roda a suíte no banco que a Aegea monta.
MIGRATIONS = (
    Path(__file__).resolve().parents[1]
    / "app/banco"
    / os.environ.get("MIGRATIONS_DE_TESTE", "migrations")
)


def aplicar_migrations(engine) -> None:
    """Pelo cursor, sem parâmetros, como o `migrar.py` da infra: `%` no SQL é literal."""
    bruta = engine.raw_connection()
    try:
        with bruta.cursor() as cursor:
            for arquivo in sorted(MIGRATIONS.glob("*.sql")):
                cursor.execute(arquivo.read_text(encoding="utf-8"))
        bruta.commit()
    finally:
        bruta.close()


def _preparar_banco_de_teste() -> str:
    url_servidor = make_url(SERVIDOR)
    administrativo = create_engine(
        url_servidor.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with administrativo.connect() as conexao:
        conexao.execute(text(f'drop database if exists "{BANCO_DE_TESTE}" with (force)'))
        conexao.execute(text(f'create database "{BANCO_DE_TESTE}"'))
    administrativo.dispose()

    url_teste = url_servidor.set(database=BANCO_DE_TESTE)
    engine = create_engine(url_teste)
    aplicar_migrations(engine)
    engine.dispose()
    return url_teste.render_as_string(hide_password=False)


try:
    URL = _preparar_banco_de_teste()
    _engine = create_engine(URL, pool_pre_ping=True)
except Exception as erro:  # qualquer falha aqui significa "sem banco"
    # Um pulo silencioso esconderia justamente os testes de banco.
    if os.environ.get("EXIGIR_BANCO_NOS_TESTES"):
        raise
    pytest.skip(f"Postgres indisponível em {SERVIDOR}: {erro}", allow_module_level=True)


@pytest.fixture
def sessao():
    """Cada teste roda numa transação desfeita ao final."""
    conexao = _engine.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()
