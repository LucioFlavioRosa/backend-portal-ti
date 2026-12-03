"""A regra de quem altera um ativo, sem banco: superusuário, owner do ativo e comum."""

from uuid import uuid4

import pytest

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Papel, UsuarioAtual
from app.dominio.politica import (
    AlvoDaEdicao,
    e_owner,
    e_superusuario,
    exigir_edicao_da_ficha,
    pode_aprovar_selo,
    pode_editar_ficha,
)

SUPERUSUARIO = Papel(codigo="superusuario", nome="Superusuário", **dict.fromkeys(BANDEIRAS, True))
COMUM = Papel(codigo="comum", nome="Comum", le_inventario=True)


def pessoa(papel: Papel | None = COMUM, *, ativa: bool = True) -> UsuarioAtual:
    return UsuarioAtual(
        id=uuid4(), nome="Pessoa", email="p@exemplo.invalid", papel=papel, ativo=ativa
    )


def test_superusuario_altera_qualquer_ativo_mesmo_sem_responsavel():
    u = pessoa(SUPERUSUARIO)
    assert e_superusuario(u)
    assert pode_editar_ficha(u, AlvoDaEdicao())


@pytest.mark.parametrize("campo", ["usuario_tecnico", "usuario_de_negocio"])
def test_owner_tecnico_ou_de_negocio_altera_o_proprio_ativo(campo):
    u = pessoa()
    assert e_owner(u, AlvoDaEdicao(**{campo: u.id}))
    assert pode_editar_ficha(u, AlvoDaEdicao(**{campo: u.id}))


def test_owner_de_outro_ativo_so_le_este():
    u = pessoa()
    alvo = AlvoDaEdicao(usuario_tecnico=uuid4(), usuario_de_negocio=uuid4())
    assert not pode_editar_ficha(u, alvo)
    with pytest.raises(NaoAutorizado, match="Só os responsáveis deste ativo"):
        exigir_edicao_da_ficha(u, alvo)


def test_responsavel_sem_conta_nao_da_permissao_a_ninguem():
    """Sem conta ligada, o alvo não tem usuário: nenhum comum vira owner por ele."""
    assert not pode_editar_ficha(pessoa(), AlvoDaEdicao())


def test_comum_sem_ser_responsavel_so_le():
    assert not pode_editar_ficha(pessoa(), AlvoDaEdicao(usuario_tecnico=uuid4()))


@pytest.mark.parametrize("papel,ativa", [(None, True), (COMUM, False)])
def test_sem_perfil_ou_conta_desativada_nao_e_owner(papel, ativa):
    u = pessoa(papel, ativa=ativa)
    assert not pode_editar_ficha(u, AlvoDaEdicao(usuario_tecnico=u.id))


def test_o_selo_e_do_aprovador_daquele_ativo():
    tecnico, negocio = pessoa(), pessoa()
    alvo = AlvoDaEdicao(usuario_tecnico=tecnico.id, usuario_de_negocio=negocio.id)
    # Dentro da TI aprova o técnico; fora dela, o de negócio (§12).
    assert pode_aprovar_selo(tecnico, alvo, "ti") and not pode_aprovar_selo(negocio, alvo, "ti")
    assert pode_aprovar_selo(negocio, alvo, "fornecedor")
    assert not pode_aprovar_selo(tecnico, alvo, "fornecedor")
    assert pode_aprovar_selo(pessoa(SUPERUSUARIO), alvo, "ti")
    assert not pode_aprovar_selo(pessoa(), AlvoDaEdicao(), "ti")
