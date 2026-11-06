"""O pico não pode virar 500 nem esgotar as conexões do banco."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import TimeoutError as TempoEsgotadoNoPool

from app.banco.sessao import MAXIMO_EXTRA, TAMANHO_DO_POOL, argumentos_do_engine
from main import criar_app


def test_o_pool_tem_teto_explicito():
    argumentos = argumentos_do_engine()
    assert argumentos["pool_size"] == TAMANHO_DO_POOL
    assert argumentos["max_overflow"] == MAXIMO_EXTRA
    assert argumentos["pool_timeout"] <= 10


def test_consultas_presas_sao_cortadas_pelo_banco():
    opcoes = argumentos_do_engine()["connect_args"]["options"]
    assert "statement_timeout=30000" in opcoes
    assert "idle_in_transaction_session_timeout=30000" in opcoes


def test_pool_esgotado_vira_503():
    app = criar_app()

    @app.get("/api/_teste_pool", include_in_schema=False)
    def _rota() -> None:
        raise TempoEsgotadoNoPool("pool cheio")

    resposta = TestClient(app, raise_server_exceptions=False).get("/api/_teste_pool")
    assert resposta.status_code == 503
    assert resposta.headers["retry-after"] == "5"
    assert "Muitos acessos" in resposta.json()["detalhe"]
