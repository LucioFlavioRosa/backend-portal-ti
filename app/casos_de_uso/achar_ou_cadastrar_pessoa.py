"""A pessoa informada por nome (e e-mail) num campo de responsável da ficha, e a de uma conta.

O campo sugere pessoas e contas e aceita um nome digitado, como o da estrutura; a ficha,
porém, guarda o vínculo com o cadastro. Achar não grava nada: só depois da permissão o
caso de uso que edita a ficha chama `cadastrar`.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import igual_sem_acento
from app.banco.contas_de_owner import a_conta_pode_ser_owner
from app.banco.gravar import inserir
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso import manter_organizacao
from app.dominio.busca_por_palavras import palavras
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.esquemas.organizacao import PessoaNova


def chave(informada: PessoaNova) -> str:
    """Quem é a mesma pessoa: o e-mail, ou o nome sem acento, caixa nem espaço repetido."""
    if informada.email:
        return f"pessoa-email:{informada.email.lower()}"
    return "pessoa-nome:" + " ".join(palavras(informada.nome))


def achar(sessao: Session, informada: PessoaNova, campo: str | None = None) -> UUID | None:
    """Acha a pessoa digitada (responsável, cadastro de pessoas, e-mail, nome).

    Pelo e-mail, quando veio, sem diferenciar caixa. Sem e-mail, só entre as pessoas sem
    e-mail, pelo nome sem acento nem caixa: quem tem e-mail é outra pessoa, de mesmo nome.

    Dois cadastros sem e-mail com o mesmo nome não dizem qual é: quem preenche escolhe na
    lista, ou digita o e-mail.

    Args:
        campo: o campo da API que a recusa de nome repetido aponta.
    Raises:
        RegraViolada: mais de uma pessoa sem e-mail com o mesmo nome.

    A trava pela chave vale até o fim da transação: dois salvamentos com a mesma pessoa
    nova não a acham ao mesmo tempo, e o segundo usa a que o primeiro cadastrou. Ela vem
    depois da trava do ativo, e nenhum caminho toma as duas na ordem inversa.
    """
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(chave(informada), 0))))
    if informada.email:
        # Em minúsculas: o e-mail é único sem distinguir caixa, por `citext` ou por índice.
        return sessao.scalar(
            select(Pessoa.id).where(func.lower(Pessoa.email) == func.lower(informada.email))
        )
    mesmas = sessao.scalars(
        select(Pessoa.id)
        .where(Pessoa.email.is_(None), igual_sem_acento(Pessoa.nome, palavras(informada.nome)))
        .limit(2)
    ).all()
    if len(mesmas) > 1:
        raise RegraViolada(
            f"Há mais de uma pessoa sem e-mail chamada {informada.nome}: "
            "escolha na lista ou informe o e-mail.",
            campo=campo,
        )
    return mesmas[0] if mesmas else None


def cadastrar(sessao: Session, informada: PessoaNova, autor: UsuarioAtual) -> UUID:
    """Com o e-mail de uma conta, a pessoa nasce ligada a ela (`manter_organizacao`)."""
    return manter_organizacao.cadastrar_pessoa(sessao, informada, autor).id


CONTA_DE_OUTRA_PESSOA = (
    "O e-mail desta conta está no cadastro de pessoas ligado a outra conta. "
    "Corrija o cadastro de pessoas antes."
)


def pessoa_da_conta(sessao: Session, conta: Usuario, autor_id: UUID) -> Pessoa:
    """Acha ou cria a pessoa do cadastro ligada à conta (pessoa do usuário, Owner, vínculo).

    Liga pelo id da conta; sem ele, pelo e-mail (o campo é `citext`), nunca pelo nome. Sem
    pessoa com esse e-mail, cadastra uma com o nome e o e-mail da conta.

    Args:
        autor_id: a conta de quem pediu, gravada em `criado_por` da pessoa nova.
    Raises:
        Conflito: o e-mail da conta está numa pessoa ligada a outra conta.
    """
    ligada = sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == conta.id))
    if ligada is not None:
        return ligada
    pelo_email = sessao.scalar(
        select(Pessoa).where(func.lower(Pessoa.email) == func.lower(conta.email)).with_for_update()
    )
    if pelo_email is not None:
        if pelo_email.usuario_id not in (None, conta.id):
            raise Conflito(CONTA_DE_OUTRA_PESSOA)
        pelo_email.usuario_id = conta.id
        sessao.flush()
        return pelo_email
    nova = Pessoa(
        nome=conta.nome, email=conta.email, usuario_id=conta.id, versao=1, criado_por=autor_id
    )
    return inserir(sessao, nova, ao_colidir=CONTA_DE_OUTRA_PESSOA)


def ligar_pessoa_de_quem_pode_ser_owner(sessao: Session, conta: Usuario, autor_id: UUID) -> None:
    """Liga a conta que pode ser Owner a uma pessoa (lista de Owners, vínculo, perfil, login).

    A lista de Owners e o `owner_id` são de pessoas: sem a pessoa, a conta com o perfil não
    seria escolhida nem editaria. Ligada pelo e-mail, a conta passa a editar na hora os
    ativos em que essa pessoa já é o Owner. A conta que não
    pode ser Owner (`contas_de_owner.pode_ser_owner`) fica como está.

    Args:
        autor_id: quem deu o perfil, ou a própria conta no login.
    Raises:
        Conflito: o e-mail da conta está numa pessoa ligada a outra conta.
    """
    if a_conta_pode_ser_owner(sessao, conta.id):
        pessoa_da_conta(sessao, conta, autor_id)
