"""A função do banco que grava o perfil do grupo (migration 0055)."""

# ruff: noqa: F401, F811

from datetime import date, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.banco.tabelas_acesso import Papel, Usuario, UsuarioEscopo
from tests.test_administrar_acessos import cria_usuario, sessao


def _aplicar(sessao, alvo, papel):
    return sessao.execute(
        text("select aplicar_perfil_do_grupo(:a, :p)"), {"a": alvo.id, "p": papel}
    ).scalar_one()


def _codigo(sessao, alvo) -> str | None:
    sessao.expire_all()
    papel_id = sessao.get(Usuario, alvo.id).papel_id
    return sessao.get(Papel, papel_id).codigo if papel_id else None


def test_ca290_a_funcao_da_o_perfil_com_alcance_total_e_sem_autor(sessao):
    alvo = cria_usuario(sessao)
    assert _aplicar(sessao, alvo, "owner") is True
    sessao.expire_all()
    conta = sessao.get(Usuario, alvo.id)
    assert _codigo(sessao, alvo) == "owner"
    assert conta.acesso_irrestrito is True and conta.papel_concedido_por is None
    assert conta.papel_concedido_em is not None


def test_ca290_o_mesmo_perfil_nao_muda_nada(sessao):
    alvo = cria_usuario(sessao)
    _aplicar(sessao, alvo, "comum")
    assert _aplicar(sessao, alvo, "comum") is False


def test_ca291_trocar_de_perfil_mantem_o_escopo_dado_pela_tela(sessao):
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=False)
    sessao.add(UsuarioEscopo(usuario_id=alvo.id, dimensao="torre", valor="Dados"))
    sessao.flush()
    assert _aplicar(sessao, alvo, "owner") is True
    sessao.expire_all()
    assert sessao.get(Usuario, alvo.id).acesso_irrestrito is False
    assert sessao.scalars(
        select(UsuarioEscopo.valor).where(UsuarioEscopo.usuario_id == alvo.id)
    ).all() == ["Dados"]


def test_ca291_tirar_o_perfil_nao_apaga_a_restricao_de_escopo(sessao):
    alvo = cria_usuario(
        sessao,
        "comum",
        acesso_irrestrito=False,
        externo=True,
        acesso_expira_em=date.today() + timedelta(days=30),
    )
    sessao.add(UsuarioEscopo(usuario_id=alvo.id, dimensao="torre", valor="Dados"))
    sessao.flush()
    assert _aplicar(sessao, alvo, None) is True
    sessao.expire_all()
    conta = sessao.get(Usuario, alvo.id)
    assert conta.papel_id is None and conta.acesso_irrestrito is False and conta.externo is False
    assert sessao.scalars(
        select(UsuarioEscopo.valor).where(UsuarioEscopo.usuario_id == alvo.id)
    ).all() == ["Dados"]


def test_ca291_quem_sai_do_grupo_e_volta_segue_restrito_a_torre_de_antes(sessao):
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=False)
    sessao.add(UsuarioEscopo(usuario_id=alvo.id, dimensao="torre", valor="Dados"))
    sessao.flush()
    _aplicar(sessao, alvo, None)
    assert _aplicar(sessao, alvo, "comum") is True
    sessao.expire_all()
    assert sessao.get(Usuario, alvo.id).acesso_irrestrito is False
    assert sessao.scalars(
        select(UsuarioEscopo.valor).where(UsuarioEscopo.usuario_id == alvo.id)
    ).all() == ["Dados"]


def test_ca291_a_funcao_encerra_as_sessoes_quando_o_perfil_muda(sessao):
    alvo = cria_usuario(sessao)
    assert _aplicar(sessao, alvo, "comum") is True
    sessao.expire_all()
    assert sessao.get(Usuario, alvo.id).sessoes_validas_desde is not None


def test_ca291_sem_mudanca_de_perfil_as_sessoes_seguem(sessao):
    alvo = cria_usuario(sessao, "comum", acesso_irrestrito=True)
    assert _aplicar(sessao, alvo, "comum") is False
    sessao.expire_all()
    assert sessao.get(Usuario, alvo.id).sessoes_validas_desde is None


def test_conta_desativada_nao_recebe_perfil(sessao):
    alvo = cria_usuario(sessao, ativo=False)
    assert _aplicar(sessao, alvo, "comum") is False
    assert _codigo(sessao, alvo) is None


def test_perfil_desconhecido_e_recusado_pelo_banco(sessao):
    alvo = cria_usuario(sessao)
    with pytest.raises(DBAPIError, match="Papel desconhecido"):
        _aplicar(sessao, alvo, "rei")


@pytest.mark.papeis_do_banco
def test_so_o_painel_app_executa_a_funcao(sessao):
    consulta = text(
        "select has_function_privilege(:r, 'aplicar_perfil_do_grupo(uuid, text)', 'execute')"
    )
    assert sessao.execute(consulta, {"r": "painel_app"}).scalar_one() is True
    assert sessao.execute(consulta, {"r": "public"}).scalar_one() is False



def test_ca290_a_funcao_limpa_prazo_e_marca_de_externo_de_quem_esta_no_grupo(sessao):
    alvo = cria_usuario(
        sessao,
        "comum",
        acesso_irrestrito=True,
        externo=True,
        acesso_expira_em=date.today() - timedelta(days=1),
    )
    assert _aplicar(sessao, alvo, "comum") is True
    sessao.expire_all()
    conta = sessao.get(Usuario, alvo.id)
    assert conta.acesso_expira_em is None and conta.externo is False
    assert _aplicar(sessao, alvo, "comum") is False
