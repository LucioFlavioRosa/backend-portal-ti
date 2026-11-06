"""O semeador só existe para o ambiente local: dado sintético não pode chegar ao Azure."""

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Torre
from app.comandos.semear_desenvolvimento import conferir_ambiente, semear
from app.configuracao import Configuracao
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)


@pytest.fixture
def sessao():
    conexao = _engine.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()


LOCAL = "postgresql+psycopg2://postgres:postgres@localhost:5434/painel_tecnologia"


def _config(**ajustes) -> Configuracao:
    return Configuracao(_env_file=None, **{"banco_url": LOCAL, **ajustes})


def test_recusa_ambiente_de_producao():
    with pytest.raises(SystemExit, match="produção"):
        conferir_ambiente(_config(ambiente="producao"))


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg2://conta@pg-painel.postgres.database.azure.com/painel_tecnologia",
        "postgresql+psycopg2://conta:x@10.1.0.4/painel_tecnologia",
        "postgresql+psycopg2://conta:x@banco.interno/painel_tecnologia",
    ],
)
def test_recusa_banco_fora_do_host_local(url):
    with pytest.raises(SystemExit, match="local"):
        conferir_ambiente(_config(banco_url=url))


@pytest.mark.parametrize(
    "url",
    [
        LOCAL,
        "postgresql+psycopg2://postgres:postgres@127.0.0.1:5434/painel_tecnologia",
        "postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia",
    ],
)
def test_aceita_o_banco_local(url):
    conferir_ambiente(_config(banco_url=url))


def test_semeia_dados_sinteticos_e_rodar_de_novo_nao_duplica(sessao):
    semear(sessao)
    sessao.flush()
    ativos = sessao.scalar(select(func.count()).select_from(Ativo))
    torres = sessao.scalar(select(func.count()).select_from(Torre))
    assert ativos >= 3
    assert torres >= 2

    semear(sessao)
    sessao.flush()
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == ativos
    assert sessao.scalar(select(func.count()).select_from(Torre)) == torres


@pytest.mark.parametrize(
    "host",
    ["prod-db", "postgres", "db", "painel", "[fe80::1]"],
)
def test_nome_sem_ponto_nao_basta_para_ser_local(host):
    url = f"postgresql+psycopg2://conta:x@{host}/painel_tecnologia"
    with pytest.raises(SystemExit, match="local"):
        conferir_ambiente(_config(banco_url=url))


def test_recusa_banco_sem_host():
    with pytest.raises(SystemExit, match="local"):
        conferir_ambiente(_config(banco_url="postgresql+psycopg2://conta:x@/painel_tecnologia"))


def test_aceita_o_servico_do_compose():
    conferir_ambiente(_config(banco_url="postgresql+psycopg2://p:p@banco:5432/painel_tecnologia"))
