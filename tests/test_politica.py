"""A regra de quem altera um ativo, sem banco: superusuário, Owner do ativo e comum (CA-279)."""

from uuid import uuid4

import pytest

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Papel, UsuarioAtual
from app.dominio.politica import (
    PENDENCIAS_DE_TODOS,
    PENDENCIAS_PROPRIAS,
    AlvoDaEdicao,
    alcance_das_pendencias,
    e_owner_do_ativo,
    e_superusuario,
    exigir_aprovar_selo,
    pode_aprovar_selo,
    pode_editar_ficha,
)

SUPERUSUARIO = Papel(codigo="superusuario", nome="Superusuário", **dict.fromkeys(BANDEIRAS, True))
OWNER = Papel(
    codigo="owner",
    nome="Owner",
    le_inventario=True,
    registra_ativo=True,
    edita_ficha_propria=True,
)
COMUM = Papel(codigo="comum", nome="Comum", le_inventario=True)


def pessoa(papel: Papel | None = COMUM, *, ativa: bool = True) -> UsuarioAtual:
    return UsuarioAtual(
        id=uuid4(), nome="Pessoa", email="p@exemplo.invalid", papel=papel, ativo=ativa
    )


def test_superusuario_altera_qualquer_ativo_mesmo_sem_owner():
    u = pessoa(SUPERUSUARIO)
    assert e_superusuario(u)
    assert pode_editar_ficha(u, AlvoDaEdicao())


def test_ca279_owner_com_perfil_altera_o_ativo_de_que_e_owner():
    u = pessoa(OWNER)
    assert e_owner_do_ativo(u, AlvoDaEdicao(usuario_owner=u.id))
    assert pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))


def test_ca279_owner_sem_perfil_so_le():
    u = pessoa(COMUM)
    assert not e_owner_do_ativo(u, AlvoDaEdicao(usuario_owner=u.id))
    assert not pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))


def test_ca279_owner_nao_edita_o_ativo_de_outro_owner():
    assert not pode_editar_ficha(pessoa(OWNER), AlvoDaEdicao(usuario_owner=uuid4()))


def test_ca279_quem_perde_o_perfil_perde_a_edicao():
    """O ativo mantém o Owner; a conta, sem o perfil, deixa de editar."""
    com_perfil = pessoa(OWNER)
    sem_perfil = UsuarioAtual(
        id=com_perfil.id, nome="Pessoa", email="p@exemplo.invalid", papel=COMUM
    )
    alvo = AlvoDaEdicao(usuario_owner=com_perfil.id)
    assert pode_editar_ficha(com_perfil, alvo)
    assert not pode_editar_ficha(sem_perfil, alvo)


def test_owner_sem_conta_ligada_nao_da_permissao_a_ninguem():
    """Sem conta ligada, o alvo não tem usuário: nenhum Owner edita por ele."""
    assert not pode_editar_ficha(pessoa(OWNER), AlvoDaEdicao())


@pytest.mark.parametrize("papel,ativa", [(None, True), (OWNER, False)])
def test_sem_perfil_ou_conta_desativada_nao_e_owner(papel, ativa):
    u = pessoa(papel, ativa=ativa)
    assert not pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))


@pytest.mark.parametrize("papel", [COMUM, OWNER])
def test_ca279_so_o_owner_do_ativo_e_o_superusuario_aprovam_o_selo(papel):
    """Dentro ou fora da TI: o responsável técnico ou de negócio não aprova (só informação)."""
    dono = pessoa(OWNER)
    alvo = AlvoDaEdicao(usuario_owner=dono.id)
    assert pode_aprovar_selo(dono, alvo)
    assert pode_aprovar_selo(pessoa(SUPERUSUARIO), alvo)
    assert not pode_aprovar_selo(pessoa(papel), alvo)
    sem_perfil = UsuarioAtual(id=dono.id, nome="Pessoa", email="p@exemplo.invalid", papel=COMUM)
    assert not pode_aprovar_selo(sem_perfil, alvo)
    with pytest.raises(NaoAutorizado, match="Só o Owner deste ativo, ou um superusuário, aprova"):
        exigir_aprovar_selo(pessoa(papel), alvo)


def test_p115_o_alcance_das_pendencias_vem_do_perfil():
    assert alcance_das_pendencias(pessoa(SUPERUSUARIO)) == PENDENCIAS_DE_TODOS
    assert alcance_das_pendencias(pessoa(OWNER)) == PENDENCIAS_PROPRIAS
    assert alcance_das_pendencias(pessoa(COMUM)) is None
    assert alcance_das_pendencias(pessoa(None)) is None
    assert alcance_das_pendencias(pessoa(OWNER, ativa=False)) is None
