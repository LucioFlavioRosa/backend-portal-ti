"""O começo e o fim de toda escrita na ficha que usa a versão do ativo."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo
from app.casos_de_uso.ler_ficha import alvo_da_edicao, buscar_ativo
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha


def conferir_versao(a: Ativo, versao: int) -> None:
    if a.versao != versao:
        raise Conflito(
            "Alguém alterou esta ficha enquanto você editava. "
            "Recarregue a página e confira antes de salvar."
        )


def carimbar(a: Ativo) -> None:
    a.versao += 1
    a.atualizado_em = datetime.now(UTC)


def para_editar(sessao: Session, id: UUID, autor: UsuarioAtual, versao: int) -> Ativo:
    """A trava de linha fecha a corrida entre conferir a versão e gravar."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    conferir_versao(a, versao)
    marcar_autor_na_sessao(sessao, autor.id)
    return a
