"""Conexão com o Postgres e a base declarativa do SQLAlchemy."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.configuracao import obter_configuracao


class Tabela(DeclarativeBase):
    """Base de todas as tabelas."""


#: Separa "sem senha porque a identidade autentica" de "sem senha no Postgres local".
HOSPEDEIRO_DO_AZURE = ".postgres.database.azure.com"


def _e_postgres_do_azure(url) -> bool:
    """Autentica por Entra ID: usuário, sem senha, num servidor do Azure."""
    return bool(
        url.username
        and url.password is None
        and (url.host or "").lower().endswith(HOSPEDEIRO_DO_AZURE)
    )


@lru_cache
def obter_engine() -> Engine:
    configuracao = obter_configuracao()
    engine = create_engine(
        configuracao.banco_url,
        echo=configuracao.banco_echo,
        pool_pre_ping=True,
        future=True,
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
