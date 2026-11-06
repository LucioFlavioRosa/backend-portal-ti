"""A matriz de edição, sem banco: quem pode, quem não pode e quem está fora do escopo."""

from uuid import uuid4

import pytest

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Escopo, Papel, UsuarioAtual
from app.dominio.politica import (
    AlvoDaEdicao,
    exigir_definir_responsaveis,
    exigir_torre_ao_registrar,
    pode_editar_ficha,
)


def pessoa(*bandeiras: str, torres=(), irrestrito=False) -> UsuarioAtual:
    papel = Papel(codigo="teste", nome="Teste", **{b: b in bandeiras for b in BANDEIRAS})
    return UsuarioAtual(
        id=uuid4(),
        nome="Pessoa",
        email="p@exemplo.invalid",
        papel=papel,
        escopo=Escopo(irrestrito=irrestrito, torres=frozenset(torres)),
    )


def test_quem_edita_qualquer_ficha_nao_depende_de_escopo():
    assert pode_editar_ficha(pessoa("edita_qualquer_ficha"), AlvoDaEdicao(torre_id="t"))


def test_quem_edita_a_torre_so_alcanca_o_escopo():
    u = pessoa("edita_ficha_da_torre", torres=("t1",))
    assert pode_editar_ficha(u, AlvoDaEdicao(torre_id="t1"))
    assert not pode_editar_ficha(u, AlvoDaEdicao(torre_id="t2"))
    assert not pode_editar_ficha(u, AlvoDaEdicao(torre_id=None))


def test_escopo_irrestrito_alcanca_ate_ativo_sem_torre():
    u = pessoa("edita_ficha_da_torre", irrestrito=True)
    assert pode_editar_ficha(u, AlvoDaEdicao())


@pytest.mark.parametrize("campo", ["usuario_tecnico", "usuario_de_negocio"])
def test_responsavel_edita_a_propria_ficha(campo):
    u = pessoa("edita_ficha_propria")
    assert pode_editar_ficha(u, AlvoDaEdicao(**{campo: u.id}))
    assert not pode_editar_ficha(u, AlvoDaEdicao(**{campo: uuid4()}))


def test_ficha_sem_responsavel_nao_e_propria_de_ninguem():
    assert not pode_editar_ficha(pessoa("edita_ficha_propria"), AlvoDaEdicao())


def test_quem_so_le_nao_edita():
    assert not pode_editar_ficha(pessoa("le_inventario"), AlvoDaEdicao(torre_id="t"))


def test_definir_responsaveis_exige_bandeira_e_alcance_das_duas_torres():
    with pytest.raises(NaoAutorizado):
        exigir_definir_responsaveis(pessoa("edita_qualquer_ficha"), "t1")
    u = pessoa("define_responsaveis", torres=("t1",))
    exigir_definir_responsaveis(u, "t1", "t1")
    with pytest.raises(NaoAutorizado, match="escopo"):
        exigir_definir_responsaveis(u, "t1", "t2")
    exigir_definir_responsaveis(pessoa("define_responsaveis", "edita_qualquer_ficha"), "t2")


def test_registrar_em_torre_fora_do_escopo_e_recusado_e_sem_torre_passa():
    u = pessoa("registra_ativo", torres=("t1",))
    exigir_torre_ao_registrar(u, None)
    exigir_torre_ao_registrar(u, "t1")
    with pytest.raises(NaoAutorizado):
        exigir_torre_ao_registrar(u, "t2")
    exigir_torre_ao_registrar(pessoa("registra_ativo", "edita_qualquer_ficha"), "t2")
