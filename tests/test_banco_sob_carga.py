"""O pico não pode virar 500 nem esgotar as conexões do banco."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.banco import sessao as modulo_da_sessao
from app.banco.sessao import (
    MAXIMO_EXTRA,
    TAMANHO_DO_POOL,
    SessaoDoPedido,
    argumentos_do_engine,
)
from main import criar_app
from tests.test_e2e_postgres import URL


def test_o_pool_tem_teto_explicito():
    argumentos = argumentos_do_engine()
    assert argumentos["pool_size"] == TAMANHO_DO_POOL
    assert argumentos["max_overflow"] == MAXIMO_EXTRA
    assert argumentos["pool_timeout"] <= 10


def test_consultas_presas_sao_cortadas_pelo_banco():
    opcoes = argumentos_do_engine()["connect_args"]["options"]
    assert "statement_timeout=30000" in opcoes
    assert "idle_in_transaction_session_timeout=30000" in opcoes


@pytest.fixture
def pool_de_uma_conexao(monkeypatch):
    """Pool real e `SessaoDoPedido`: só o tamanho e a espera são menores."""
    engine = create_engine(
        URL,
        **{**argumentos_do_engine(), "pool_size": 1, "max_overflow": 0, "pool_timeout": 0.2},
    )
    fabrica = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(modulo_da_sessao, "obter_fabrica_de_sessao", lambda: fabrica)
    yield engine
    engine.dispose()


def test_pedido_interrompido_devolve_a_conexao(pool_de_uma_conexao):
    """Sem commit nem rollback (`GeneratorExit` não é `Exception`), só o `close` a devolve."""
    pedido = modulo_da_sessao.obter_sessao()
    sessao = next(pedido)
    sessao.execute(text("select 1"))
    assert pool_de_uma_conexao.pool.checkedout() == 1

    pedido.close()

    # `sessao` segue referenciada: a coleta de lixo não pode devolver a conexão no lugar dele.
    assert pool_de_uma_conexao.pool.checkedout() == 0


def _cliente_com_rotas_de_teste() -> TestClient:
    app = criar_app()

    @app.get("/api/_teste_pool", include_in_schema=False)
    def _consulta(sessao: SessaoDoPedido) -> dict[str, int]:
        return {"um": sessao.execute(text("select 1")).scalar_one()}

    @app.get("/api/_teste_pool_falha", include_in_schema=False)
    def _falha_depois_de_consultar(sessao: SessaoDoPedido) -> None:
        sessao.execute(text("select 1"))
        raise RuntimeError("falha depois de usar a conexão")

    return TestClient(app, raise_server_exceptions=False)


def test_pool_esgotado_vira_503_e_atende_quando_a_conexao_volta(pool_de_uma_conexao):
    cliente = _cliente_com_rotas_de_teste()

    with pool_de_uma_conexao.connect():
        resposta = cliente.get("/api/_teste_pool")

    assert resposta.status_code == 503
    assert resposta.headers["retry-after"] == "5"
    assert "Muitos acessos" in resposta.json()["detalhe"]
    assert cliente.get("/api/_teste_pool").json() == {"um": 1}


@pytest.mark.parametrize(
    ("rota", "situacao"), [("/api/_teste_pool", 200), ("/api/_teste_pool_falha", 500)]
)
def test_o_pedido_devolve_a_conexao_ao_terminar(pool_de_uma_conexao, rota, situacao):
    """Conexão que não volta esgota o pool, e o pico vira 503 para todo mundo."""
    cliente = _cliente_com_rotas_de_teste()

    for _ in range(2):
        assert cliente.get(rota).status_code == situacao
        assert pool_de_uma_conexao.pool.checkedout() == 0
