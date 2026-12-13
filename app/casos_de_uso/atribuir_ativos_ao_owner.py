"""Tornar Owner destes ativos: o superusuário grava a pessoa da conta no campo Owner."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import AtivoEvento
from app.casos_de_uso.achar_ou_cadastrar_pessoa import pessoa_da_conta
from app.casos_de_uso.administrar_acessos import exigir_administrador
from app.casos_de_uso.edicao_de_ativo import carimbar, quebrar_selo
from app.casos_de_uso.ler_ficha import buscar_ativo
from app.dominio.erros import NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import BANDEIRA_DO_OWNER

SEM_PERFIL_DE_OWNER = (
    "Esta conta ainda não tem o perfil Owner. Dê o perfil Owner antes de torná-la Owner "
    "de ativos."
)
#: O mesmo motivo de quebra do selo da troca do Owner pela paisagem.
OWNER_ALTERADO = "Owner alterado"


def _exigir_perfil_de_owner(sessao: Session, conta: Usuario) -> None:
    """Recusa a conta desativada ou sem perfil ativo com a bandeira do Owner."""
    papel = sessao.get(Papel, conta.papel_id) if conta.papel_id is not None else None
    da_owner = papel is not None and papel.ativo and getattr(papel, BANDEIRA_DO_OWNER)
    if not (conta.ativo and da_owner):
        raise RegraViolada(SEM_PERFIL_DE_OWNER)


def atribuir_ativos_ao_owner(
    sessao: Session, usuario_id: UUID, ativo_ids: list[UUID], solicitante: UsuarioAtual
) -> None:
    """Torna a conta Owner dos ativos (tornar Owner, atribuir dono, transição, owner_id).

    Grava em cada ativo o `owner_id` = a pessoa ligada à conta (achada pelo e-mail ou
    cadastrada, se ainda não houver) e um evento no histórico. O ativo que já é dela fica
    como está, sem evento. Trocar um Owner que existia quebra o selo, como na paisagem.

    Args:
        usuario_id: a conta que passa a ser Owner; precisa ter o perfil Owner ou Superusuário.
        ativo_ids: os ativos marcados; repetidos contam uma vez.
    Raises:
        NaoAutorizado: quem pede não é superusuário.
        NaoEncontrado: a conta ou algum ativo não existe.
        RegraViolada: a conta não tem o perfil Owner nem Superusuário.
        Conflito: o e-mail da conta está numa pessoa ligada a outra conta.
    """
    exigir_administrador(solicitante)
    conta = sessao.get(Usuario, usuario_id)
    if conta is None:
        raise NaoEncontrado("Usuário não encontrado.")
    _exigir_perfil_de_owner(sessao, conta)
    # Em ordem de id: duas atribuições ao mesmo tempo travam os ativos na mesma ordem.
    ativos = [buscar_ativo(sessao, i, trava=True) for i in sorted(set(ativo_ids))]
    pessoa = pessoa_da_conta(sessao, conta, solicitante.id)
    marcar_autor_na_sessao(sessao, solicitante.id)
    for a in ativos:
        antes = a.owner_id
        if antes == pessoa.id:
            continue
        a.owner_id = pessoa.id
        carimbar(a)
        sessao.add(
            AtivoEvento(
                ativo_id=a.id,
                tipo="owner_atribuido",
                texto=f"{pessoa.nome} passou a ser o Owner do ativo, por {solicitante.nome}.",
                dados={"owner_id": str(pessoa.id), "antes": str(antes) if antes else None},
                por=solicitante.id,
            )
        )
        if antes is not None:
            quebrar_selo(sessao, a.id, [OWNER_ALTERADO], solicitante.id)
    sessao.flush()
