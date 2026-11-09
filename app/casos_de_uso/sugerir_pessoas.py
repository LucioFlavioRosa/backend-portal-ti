"""Nomes para os campos de pessoa da estrutura: quem está cadastrado e quem tem acesso.

O campo grava texto; a sugestão só poupa digitação. Quem está nas duas listas (mesmo
e-mail) aparece uma vez, como pessoa cadastrada.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import contem_todas
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.busca_por_palavras import palavras
from app.esquemas.organizacao import SugestaoDePessoa

TETO_DAS_SUGESTOES = 20


def sugerir(sessao: Session, q: str | None) -> list[SugestaoDePessoa]:
    termos = palavras(q)
    if not termos:
        return []
    pessoas = sessao.execute(
        select(Pessoa.nome, Pessoa.email)
        .where(contem_todas([Pessoa.nome, Pessoa.email], termos))
        .order_by(Pessoa.nome)
        .limit(TETO_DAS_SUGESTOES)
    ).all()
    # Conta com papel e ativa: é quem entra no portal hoje.
    contas = sessao.execute(
        select(Usuario.nome, Usuario.email)
        .where(
            Usuario.ativo.is_(True),
            Usuario.papel_id.is_not(None),
            contem_todas([Usuario.nome, Usuario.email], termos),
        )
        .order_by(Usuario.nome)
        .limit(TETO_DAS_SUGESTOES)
    ).all()
    ja_cadastrados = {e.lower() for _, e in pessoas if e}
    saida = [SugestaoDePessoa(nome=n, email=e, origem="pessoa") for n, e in pessoas]
    saida += [
        SugestaoDePessoa(nome=n, email=e, origem="acesso")
        for n, e in contas
        if e.lower() not in ja_cadastrados
    ]
    return sorted(saida, key=lambda s: s.nome.lower())[:TETO_DAS_SUGESTOES]
