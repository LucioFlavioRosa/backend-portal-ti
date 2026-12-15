"""Relatório das pessoas a conferir: sem e-mail ou com vários nomes (C.3, D21)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.nome_de_pessoa import parece_varias_pessoas

SEM_EMAIL = "sem e-mail"
VARIOS_NOMES = "parece mais de uma pessoa"
#: Os campos do ativo que apontam para uma pessoa, com o nome de cada um na tela.
CAMPOS_DE_PESSOA = (
    ("responsavel_tecnico_id", "responsável técnico"),
    ("responsavel_negocio_id", "responsável de negócio"),
    ("owner_id", "Owner"),
)


@dataclass(frozen=True)
class LinhaDoRelatorio:
    """Uma pessoa a conferir num campo de um ativo, e o que conferir."""

    pessoa: str
    email: str | None
    #: Nulo quando a pessoa não está em nenhum ativo.
    ativo: str | None
    campo: str | None
    situacao: str


def _situacao(p: Pessoa) -> str | None:
    motivos = [
        m
        for m, vale in ((SEM_EMAIL, not p.email), (VARIOS_NOMES, parece_varias_pessoas(p.nome)))
        if vale
    ]
    return "; ".join(motivos) or None


def relatorio(sessao: Session) -> list[LinhaDoRelatorio]:
    """Lista as pessoas sem e-mail ou com vários nomes, com os ativos e os campos (C.3, pessoas).

    Só lê: nada é apagado, separado ou ganha e-mail; o superusuário resolve à mão.

    Returns:
        Uma linha por pessoa e campo de ativo, na ordem do nome da pessoa e do ativo; a
        pessoa que não está em ativo nenhum sai numa linha só, sem ativo nem campo.
    """
    linhas: list[LinhaDoRelatorio] = []
    for p in sessao.scalars(select(Pessoa).order_by(Pessoa.nome)):
        situacao = _situacao(p)
        if situacao is None:
            continue
        colunas = [getattr(Ativo, c) for c, _ in CAMPOS_DE_PESSOA]
        ativos = sessao.scalars(
            select(Ativo).where(or_(*(c == p.id for c in colunas))).order_by(Ativo.nome)
        ).all()
        usos = [
            (a.nome, rotulo)
            for a in ativos
            for coluna, rotulo in CAMPOS_DE_PESSOA
            if getattr(a, coluna) == p.id
        ]
        linhas += [
            LinhaDoRelatorio(p.nome, p.email, ativo, campo, situacao)
            for ativo, campo in usos or [(None, None)]
        ]
    return linhas
