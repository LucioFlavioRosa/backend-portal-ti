"""Nomes para os campos de pessoa da estrutura: quem está cadastrado e quem tem acesso.

O campo grava texto; a sugestão só poupa digitação. Quem está nas duas listas (mesmo
e-mail) aparece uma vez, como pessoa cadastrada.
"""

from __future__ import annotations

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import contem_todas
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.busca_por_palavras import palavras
from app.dominio.relogio import RelogioDoSistema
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
            Usuario.ativo.is_(True),
            Papel.ativo.is_(True),
            or_(
                Usuario.acesso_expira_em.is_(None),
                Usuario.acesso_expira_em >= RelogioDoSistema().hoje(),
            ),
            ~exists().where(Pessoa.email == Usuario.email),
            contem_todas([Usuario.nome, Usuario.email], termos),
        )
        .order_by(Usuario.nome)
        .limit(TETO_DAS_SUGESTOES)
    ).all()
    saida = [SugestaoDePessoa(nome=n, email=e, origem="pessoa", pessoa_id=i) for i, n, e in pessoas]
    saida += [SugestaoDePessoa(nome=n, email=e, origem="acesso") for n, e in contas]
    return sorted(saida, key=lambda s: s.nome.lower())[:TETO_DAS_SUGESTOES]
