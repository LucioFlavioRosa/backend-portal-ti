"""A pessoa informada por nome (e e-mail) num campo de responsável da ficha.

O campo sugere pessoas e contas e aceita um nome digitado, como o da estrutura; a ficha,
porém, guarda o vínculo com o cadastro. Achar não grava nada: só depois da permissão o
caso de uso que edita a ficha chama `cadastrar`.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import igual_sem_acento
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso import manter_organizacao
from app.dominio.busca_por_palavras import palavras
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.esquemas.organizacao import PessoaNova


def chave(informada: PessoaNova) -> str:
    """Quem é a mesma pessoa: o e-mail, ou o nome sem acento, caixa nem espaço repetido."""
    if informada.email:
        return f"pessoa-email:{informada.email.lower()}"
    return "pessoa-nome:" + " ".join(palavras(informada.nome))


def achar(sessao: Session, informada: PessoaNova) -> UUID | None:
    """Pelo e-mail, quando veio; senão pelo nome, sem acento nem caixa.

    Dois cadastros com o mesmo nome não dizem qual é: quem preenche escolhe na lista,
    onde o e-mail os separa.

    A trava pela chave vale até o fim da transação: dois salvamentos com a mesma pessoa
    nova não a acham ao mesmo tempo, e o segundo usa a que o primeiro cadastrou. Ela vem
    depois da trava do ativo, e nenhum caminho toma as duas na ordem inversa.
    """
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(chave(informada), 0))))
    if informada.email:
        return sessao.scalar(select(Pessoa.id).where(Pessoa.email == informada.email))
    mesmas = sessao.scalars(
        select(Pessoa.id).where(igual_sem_acento(Pessoa.nome, palavras(informada.nome))).limit(2)
    ).all()
    if len(mesmas) > 1:
        raise RegraViolada(
            f"Há mais de uma pessoa chamada {informada.nome}: escolha na lista, pelo e-mail."
        )
    return mesmas[0] if mesmas else None


def cadastrar(sessao: Session, informada: PessoaNova, autor: UsuarioAtual) -> UUID:
    """Com o e-mail de uma conta, a pessoa nasce ligada a ela (`manter_organizacao`)."""
    return manter_organizacao.cadastrar_pessoa(sessao, informada, autor).id
