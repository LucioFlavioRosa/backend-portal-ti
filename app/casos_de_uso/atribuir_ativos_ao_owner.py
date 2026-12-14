"""Tornar Owner destes ativos: o superusuário grava a pessoa da conta no campo Owner."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.contas_de_owner import a_conta_pode_ser_owner
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import AtivoEvento
from app.casos_de_uso.achar_ou_cadastrar_pessoa import pessoa_da_conta
from app.casos_de_uso.administrar_acessos import exigir_administrador
from app.casos_de_uso.edicao_de_ativo import carimbar, quebrar_selo
from app.casos_de_uso.editar_paisagem import MOTIVO_DA_QUEBRA
from app.casos_de_uso.ler_ficha import buscar_ativo
from app.dominio.erros import NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual

SEM_PERFIL_DE_OWNER = (
    "Esta conta ainda não tem o perfil Owner. Dê o perfil Owner antes de torná-la Owner "
    "de ativos."
)



def atribuir_ativos_ao_owner(
    sessao: Session, usuario_id: UUID, ativo_ids: list[UUID], solicitante: UsuarioAtual
) -> None:
    """Torna a conta Owner dos ativos (tornar Owner, atribuir dono, transição, owner_id).

    Grava em cada ativo o `owner_id` = a pessoa ligada à conta (achada pelo e-mail ou
    cadastrada, se ainda não houver) e um evento no histórico, sem versão otimista: o
    contrato leva só os ids. O ativo que já é dela fica
    como está, sem evento. Trocar um Owner que existia quebra o selo, como na paisagem.

    Args:
        usuario_id: a conta que passa a ser Owner; precisa ter o perfil Owner ou Superusuário.
        ativo_ids: os ativos marcados; repetidos contam uma vez.
    Raises:
        NaoAutorizado: quem pede não é superusuário.
        NaoEncontrado: a conta ou algum ativo não existe.
        RegraViolada: a conta não tem o perfil Owner nem Superusuário, está desativada ou
            o acesso dela venceu.
        Conflito: o e-mail da conta está numa pessoa ligada a outra conta.
    """
    exigir_administrador(solicitante)
    conta = sessao.get(Usuario, usuario_id)
    if conta is None:
        raise NaoEncontrado("Usuário não encontrado.")
    if not a_conta_pode_ser_owner(sessao, conta.id):
        raise RegraViolada(SEM_PERFIL_DE_OWNER)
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
            quebrar_selo(sessao, a.id, [MOTIVO_DA_QUEBRA["owner_id"]], solicitante.id)
    sessao.flush()
