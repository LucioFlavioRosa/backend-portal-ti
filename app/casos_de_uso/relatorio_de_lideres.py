"""Relatório dos líderes da torre que pedem conferência depois da 0048 (CA-284, A1)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_organizacao import LiderDaTorre, Pessoa, Torre
from app.dominio.nome_do_ativo import nome_normalizado

SEM_PESSOA = "sem pessoa no cadastro: cadastre a pessoa e defina o líder de novo"
SEM_EMAIL = "pessoa sem e-mail: complete o e-mail no cadastro"
SO_TEXTO = "só o texto antigo, sem líder: aplique a 0048 ou defina o líder"


@dataclass(frozen=True)
class LinhaDoRelatorio:
    """Um líder de torre que alguém precisa conferir, e o que fazer."""

    torre_id: str
    torre: str
    lider: str
    situacao: str


def relatorio(sessao: Session) -> list[LinhaDoRelatorio]:
    """Lista os líderes da torre a conferir (pessoa criada sem e-mail, nome ambíguo, sem pessoa).

    O líder casa com as pessoas pelo nome normalizado (sem acento, minúsculo, espaços
    colapsados), a mesma regra da 0048. O líder com uma pessoa de e-mail não entra.

    Returns:
        As linhas por torre e líder, na ordem do nome da torre.
    """
    pessoas = list(sessao.execute(select(Pessoa.nome, Pessoa.email)))
    quantas = Counter(nome_normalizado(nome) for nome, _ in pessoas)
    com_email = {nome_normalizado(nome) for nome, email in pessoas if email}
    linhas: list[LinhaDoRelatorio] = []
    consulta = (
        select(Torre, LiderDaTorre.nome)
        .outerjoin(LiderDaTorre, LiderDaTorre.torre_id == Torre.id)
        .where(~Torre.business_partners)
        .order_by(Torre.nome, LiderDaTorre.ordem)
    )
    for torre, lider in sessao.execute(consulta):
        if lider is None:
            if (torre.lider or "").strip():
                linhas.append(LinhaDoRelatorio(torre.id, torre.nome, torre.lider.strip(), SO_TEXTO))
            continue
        chave = nome_normalizado(lider)
        if quantas[chave] > 1:
            situacao = f"{quantas[chave]} pessoas com este nome: confira e defina o líder"
        elif quantas[chave] == 0:
            situacao = SEM_PESSOA
        elif chave not in com_email:
            situacao = SEM_EMAIL
        else:
            continue
        linhas.append(LinhaDoRelatorio(torre.id, torre.nome, lider, situacao))
    return linhas
