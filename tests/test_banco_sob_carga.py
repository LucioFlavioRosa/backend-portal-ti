"""O pico não pode virar 500 nem esgotar as conexões do banco."""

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


def test_pool_esgotado_vira_503_e_o_servico_volta(monkeypatch):
    """Pool real, conexão real presa e `SessaoDoPedido`: só o tamanho e a espera são menores."""
    engine = create_engine(
        URL,
        **{**argumentos_do_engine(), "pool_size": 1, "max_overflow": 0, "pool_timeout": 0.2},
    )
    fabrica = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(modulo_da_sessao, "obter_fabrica_de_sessao", lambda: fabrica)

    app = criar_app()

    @app.get("/api/_teste_pool", include_in_schema=False)
    def _rota(sessao: SessaoDoPedido) -> dict[str, int]:
        return {"um": sessao.execute(text("select 1")).scalar_one()}

    cliente = TestClient(app, raise_server_exceptions=False)
    try:
        with engine.connect():
            resposta = cliente.get("/api/_teste_pool")

        assert resposta.status_code == 503
        assert resposta.headers["retry-after"] == "5"
        assert "Muitos acessos" in resposta.json()["detalhe"]

        # A conexão voltou ao pool: o 503 não deixa a réplica presa.
        assert cliente.get("/api/_teste_pool").json() == {"um": 1}
    finally:
        engine.dispose()
