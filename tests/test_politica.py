"""A regra de quem altera um ativo, sem banco: superusuário, Owner do ativo e comum (CA-279)."""

from uuid import uuid4

import pytest

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Papel, UsuarioAtual
from app.dominio.politica import (
    AlvoDaEdicao,
    e_owner_do_ativo,
    e_superusuario,
    exigir_edicao_da_ficha,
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


@pytest.mark.parametrize("campo", ["usuario_tecnico", "usuario_de_negocio"])
@pytest.mark.parametrize("papel", [COMUM, OWNER])
def test_ca279_responsavel_tecnico_ou_de_negocio_sem_ser_owner_so_le(campo, papel):
    """Os responsáveis são só informação: nem com o perfil Owner dão edição."""
    u = pessoa(papel)
    alvo = AlvoDaEdicao(**{campo: u.id})
    assert not pode_editar_ficha(u, alvo)
    with pytest.raises(NaoAutorizado, match="Só o Owner deste ativo"):
        exigir_edicao_da_ficha(u, alvo)


def test_ca279_owner_do_registro_sem_o_perfil_owner_so_le():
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


def test_o_selo_e_do_aprovador_daquele_ativo():
    tecnico, negocio = pessoa(), pessoa()
    alvo = AlvoDaEdicao(usuario_tecnico=tecnico.id, usuario_de_negocio=negocio.id)
    # Dentro da TI aprova o técnico; fora dela, o de negócio (§12).
    assert pode_aprovar_selo(tecnico, alvo, "ti") and not pode_aprovar_selo(negocio, alvo, "ti")
    assert pode_aprovar_selo(negocio, alvo, "fornecedor")
    assert not pode_aprovar_selo(tecnico, alvo, "fornecedor")
    assert pode_aprovar_selo(pessoa(SUPERUSUARIO), alvo, "ti")
    assert not pode_aprovar_selo(pessoa(), AlvoDaEdicao(), "ti")
