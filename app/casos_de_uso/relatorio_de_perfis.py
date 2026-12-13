"""O relatório da troca dos papéis antigos pelos perfis superusuário, Owner e comum."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import exists, func, select, text
from sqlalchemy.orm import Session, aliased

from app.banco.contas_de_owner import pode_ser_owner
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa

SUPERUSUARIO = "superusuario"
COMUM = "comum"


@dataclass(frozen=True)
class LinhaDoRelatorio:
    """Uma pessoa: o papel antigo, o perfil novo proposto e de quantos ativos é owner."""

    nome: str
    email: str
    ativa: bool
    #: O código do papel antes da 0039; nulo é quem nunca teve papel.
    papel_antigo: str | None
    #: `superusuario`, `comum` ou nulo (sem acesso, como o convidado externo).
    perfil_proposto: str | None
    #: Ativos em que a pessoa ligada à conta está no campo Owner (`owner_id`).
    owner_de: int
    observacao: str = ""


@dataclass(frozen=True)
class ResumoDosResponsaveis:
    """Os ativos em uso sem um Owner que os edite, para planejar a atribuição."""

    ativos: int
    #: Sem ninguém no campo Owner.
    sem_owner_no_campo: int
    #: Com uma pessoa no campo Owner, mas sem conta que possa ser Owner (perfil, em vigor).
    owner_sem_perfil: int

    @property
    def sem_owner(self) -> int:
        """Os ativos que só o superusuário edita: sem Owner, ou com Owner sem o perfil."""
        return self.sem_owner_no_campo + self.owner_sem_perfil


def _papeis_antigos(sessao: Session) -> dict:
    """Lê a cópia da 0039, se ela já rodou; antes dela, o papel de agora é o antigo."""
    if sessao.scalar(text("select to_regclass('papel_atribuicao_anterior')")) is None:
        return {}
    return dict(
        sessao.execute(text("select usuario_id, papel_codigo from papel_atribuicao_anterior"))
        .tuples()
        .all()
    )


def _owner_de(sessao: Session) -> dict:
    pessoa = aliased(Pessoa)
    linhas = sessao.execute(
        select(pessoa.usuario_id, func.count(func.distinct(Ativo.id)))
        .join(Ativo, Ativo.owner_id == pessoa.id)

        .where(pessoa.usuario_id.is_not(None))
        .group_by(pessoa.usuario_id)
    )
    return dict(linhas.tuples().all())


def _proposto(papel_atual: str | None, papel_antigo: str | None) -> str | None:
    if papel_atual == SUPERUSUARIO:
        return SUPERUSUARIO
    # Ninguém vira superusuário sozinho: todo papel concedido vira Comum.
    if papel_atual or papel_antigo:
        return COMUM
    return None


def relatorio(
    sessao: Session, superusuario_inicial_email: str | None = None
) -> list[LinhaDoRelatorio]:
    """Lista cada pessoa com o papel antigo e o perfil novo (troca de papéis, migração).

    Só lê. Roda antes e depois da migration 0039.

    Args:
        superusuario_inicial_email: o e-mail configurado no servidor; a linha dele avisa
            que a conta vira superusuário ao entrar, se não houver nenhum.
    """
    antigos = _papeis_antigos(sessao)
    owner = _owner_de(sessao)
    papel = aliased(Papel)
    contas = sessao.execute(
        select(Usuario, papel.codigo)
        .outerjoin(papel, papel.id == Usuario.papel_id)
        .order_by(Usuario.nome, Usuario.email)
    ).all()
    alvo = (superusuario_inicial_email or "").strip().lower()
    linhas = []
    for u, codigo in contas:
        antigo = antigos.get(u.id, codigo)
        proposto = _proposto(codigo, antigo)
        nota = ""
        if alvo and u.email.lower() == alvo and proposto != SUPERUSUARIO:
            nota = "vira superusuário ao entrar, se ainda não houver nenhum"
        elif proposto is None:
            nota = "sem acesso até um superusuário conceder"
        linhas.append(
            LinhaDoRelatorio(
                nome=u.nome,
                email=u.email,
                ativa=u.ativo,
                papel_antigo=antigo,
                perfil_proposto=proposto,
                owner_de=owner.get(u.id, 0),
                observacao=nota,
            )
        )
    return linhas


def resumo_dos_responsaveis(sessao: Session) -> ResumoDosResponsaveis:
    """Conta os ativos sem Owner que os edite (sem owner, atribuir Owner, transição).

    Considera só os ativos em uso (fora os descontinuados). O Owner conta pelo campo
    `owner_id` e pela conta da pessoa (`contas_de_owner.pode_ser_owner`); o técnico e o
    negócio não contam.
    """
    em_uso = Ativo.situacao != "desativado"
    com_perfil = exists().where(
        Pessoa.id == Ativo.owner_id, Usuario.id == Pessoa.usuario_id, pode_ser_owner()
    )

    def contar(*condicoes) -> int:  # noqa: ANN002
        return sessao.scalar(select(func.count(Ativo.id)).where(em_uso, *condicoes))

    return ResumoDosResponsaveis(
        ativos=contar(),
        sem_owner_no_campo=contar(Ativo.owner_id.is_(None)),
        owner_sem_perfil=contar(Ativo.owner_id.is_not(None), ~com_perfil),
    )