"""Relatório dos líderes da torre que pedem conferência depois da 0051 (CA-284, A1)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_organizacao import LiderDaTorre, Pessoa, Torre
from app.dominio.nome_do_ativo import nome_normalizado

SEM_PESSOA = "sem pessoa no cadastro: cadastre a pessoa e use a troca de líder"
SEM_EMAIL = "pessoa sem e-mail: complete o e-mail no cadastro"


@dataclass(frozen=True)
class LinhaDoRelatorio:
    """Um líder de torre que alguém precisa conferir, e o que fazer."""

    torre_id: str
    torre: str
    lider: str
    situacao: str


def relatorio(sessao: Session) -> list[LinhaDoRelatorio]:
    """Lista os líderes da torre a conferir (pessoa sem e-mail, nome ambíguo, sem pessoa).

    O líder sem pessoa casa com o cadastro pelo nome normalizado (`nome_normalizado`, a regra
    que a 0051 repete em SQL). Só entram os líderes em vigor; o com pessoa de e-mail, não.

    Returns:
        As linhas por torre e líder, na ordem do nome da torre.
    """
    quantas = Counter(nome_normalizado(nome) for nome in sessao.scalars(select(Pessoa.nome)))
    consulta = (
        select(Torre.id, Torre.nome, LiderDaTorre.nome_atual, LiderDaTorre.pessoa_id, Pessoa.email)
        .join(LiderDaTorre, LiderDaTorre.torre_id == Torre.id)
        .outerjoin(Pessoa, Pessoa.id == LiderDaTorre.pessoa_id)
        .where(~Torre.business_partners, LiderDaTorre.ativo)
        .order_by(Torre.nome, LiderDaTorre.ordem)
    )
    linhas: list[LinhaDoRelatorio] = []
    for torre_id, torre, lider, pessoa_id, email in sessao.execute(consulta):
        if pessoa_id is not None:
            situacao = None if email else SEM_EMAIL
        elif (n := quantas[nome_normalizado(lider)]) > 1:
            situacao = f"{n} pessoas com este nome: escolha a certa na troca de líder"
        else:
            situacao = SEM_PESSOA
        if situacao:
            linhas.append(LinhaDoRelatorio(torre_id, torre, lider, situacao))
    return linhas
