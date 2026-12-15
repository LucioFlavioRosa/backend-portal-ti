"""Nomes para os campos de pessoa da estrutura: quem está cadastrado e quem tem acesso.

O campo grava texto; a sugestão só poupa digitação. Quem está nas duas listas (mesmo
e-mail) aparece uma vez, como pessoa cadastrada.
"""

from __future__ import annotations

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import contem_todas
from app.banco.contas_de_owner import conta_em_vigor
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.busca_por_palavras import palavras
from app.dominio.nome_de_pessoa import parece_varias_pessoas
from app.esquemas.organizacao import SugestaoDePessoa

TETO_DAS_SUGESTOES = 20


def sugerir(sessao: Session, q: str | None) -> list[SugestaoDePessoa]:
    termos = palavras(q)
    if not termos:
        return []
    pessoas = sessao.execute(
        select(Pessoa.id, Pessoa.nome, Pessoa.email)
        .where(contem_todas([Pessoa.nome, Pessoa.email], termos))
        .order_by(Pessoa.nome)
        .limit(TETO_DAS_SUGESTOES)
    ).all()
    # A régua da autorização: conta ativa, papel ativo e acesso que vale até o dia do prazo.
    # A repetida sai na consulta, e não depois do teto: senão ocuparia o lugar de outra.
    contas = sessao.execute(
        select(Usuario.nome, Usuario.email)
        .join(Papel, Papel.id == Usuario.papel_id)
        .where(
            conta_em_vigor(),
            Papel.ativo.is_(True),
            ~exists().where(func.lower(Pessoa.email) == func.lower(Usuario.email)),
            contem_todas([Usuario.nome, Usuario.email], termos),
        )
        .order_by(Usuario.nome)
        .limit(TETO_DAS_SUGESTOES)
    ).all()
    saida = [
        SugestaoDePessoa(
            nome=n,
            email=e,
            origem="pessoa",
            pessoa_id=i,
            parece_varias_pessoas=parece_varias_pessoas(n),
        )
        for i, n, e in pessoas
    ]
    saida += [
        SugestaoDePessoa(
            nome=n, email=e, origem="acesso", parece_varias_pessoas=parece_varias_pessoas(n)
        )
        for n, e in contas
    ]
    return sorted(saida, key=lambda s: s.nome.lower())[:TETO_DAS_SUGESTOES]
