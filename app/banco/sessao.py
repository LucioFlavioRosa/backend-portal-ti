"""Conexão com o Postgres e a base declarativa do SQLAlchemy."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.configuracao import obter_configuracao


class Tabela(DeclarativeBase):
    """Base de todas as tabelas."""


def ler_num_instante[T](sessao: Session, ler: Callable[[Session], T]) -> T:
    """Roda a leitura numa transação REPEATABLE READ própria (instantâneo, foto, consistente).

    Todas as consultas de `ler` enxergam o mesmo instante do banco: uma ligação nunca aponta
    para o que foi lido antes de outra pessoa mudar. Quando a sessão já está presa a uma
    conexão aberta por quem chamou (os testes), lê nela mesma.
    """
    conexao = sessao.get_bind()
    if not isinstance(conexao, Engine):
        return ler(sessao)
    with Session(conexao.execution_options(isolation_level="REPEATABLE READ")) as s:
        return ler(s)


#: Separa "sem senha porque a identidade autentica" de "sem senha no Postgres local".
HOSPEDEIRO_DO_AZURE = ".postgres.database.azure.com"


def _e_postgres_do_azure(url) -> bool:
    """Autentica por Entra ID: usuário, sem senha, num servidor do Azure."""
    return bool(
        url.username
        and url.password is None
        and (url.host or "").lower().endswith(HOSPEDEIRO_DO_AZURE)
    )


#: Teto por réplica: `--workers 1`, no máximo 2 réplicas, logo até 20 conexões no B1ms.
TAMANHO_DO_POOL = 5
MAXIMO_EXTRA = 5
#: Teto de pedidos em andamento (`seguranca/limite_de_concorrencia.py`). Precisa caber no pool;
#: a folga é dos arquivos, que têm fila própria e usam o banco por pouco tempo.
PEDIDOS_SIMULTANEOS = TAMANHO_DO_POOL + MAXIMO_EXTRA - 2


def argumentos_do_engine() -> dict[str, object]:
    return {
        "pool_size": TAMANHO_DO_POOL,
        "max_overflow": MAXIMO_EXTRA,
        # Falha rápido no pico: melhor um 503 claro do que a tela presa.
        "pool_timeout": 10,
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "connect_args": {
            "options": "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=30000"
        },
    }


@lru_cache
def obter_engine() -> Engine:
    configuracao = obter_configuracao()
    engine = create_engine(
        configuracao.banco_url,
        echo=configuracao.banco_echo,
        future=True,
        **argumentos_do_engine(),
    )

    # O token vale cerca de uma hora e só é conferido no login, então é buscado a
    # cada conexão nova, e não fixado na URL.
    if _e_postgres_do_azure(engine.url):
        from app.seguranca.identidade_azure import token_para_postgres

        @event.listens_for(engine, "do_connect")
        def _token_no_lugar_da_senha(dialeto, registro, args, parametros):  # noqa: ANN001
            parametros["password"] = token_para_postgres()

    return engine


@lru_cache
def obter_fabrica_de_sessao() -> sessionmaker[Session]:
    return sessionmaker(bind=obter_engine(), expire_on_commit=False, future=True)


def obter_sessao() -> Iterator[Session]:
    """Uma sessão por requisição: commit no caminho feliz, rollback em qualquer exceção."""
    sessao = obter_fabrica_de_sessao()()
    try:
        yield sessao
        sessao.commit()
    except Exception:
        sessao.rollback()
        raise
    finally:
        sessao.close()


#: `scope="function"`: o commit roda antes de a resposta sair. Sem isso, um commit que
#: falha aconteceria com o cliente já tendo recebido sucesso.
SessaoDoPedido = Annotated[Session, Depends(obter_sessao, scope="function")]
