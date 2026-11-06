"""Autorização: papel, escopo e prazo, sem banco."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from app.dominio.identidade import BANDEIRAS, Escopo, Papel, UsuarioAtual


def pessoa(papel: Papel | None, escopo: Escopo | None = None, **ajustes) -> UsuarioAtual:
    return UsuarioAtual(
        id=ajustes.pop("id", uuid4()),
        nome="Fulano",
        email="f@exemplo.invalid",
        papel=papel,
        escopo=escopo or Escopo.total(),
        **ajustes,
    )


LEITURA = Papel(codigo="leitura", nome="Leitura", le_inventario=True)
PLATAFORMA = Papel(codigo="plataforma", nome="Plataforma", **dict.fromkeys(BANDEIRAS, True))


def test_sem_prazo_nao_vence():
    assert not pessoa(PLATAFORMA).acesso_vencido(hoje=date(2030, 1, 1))


def test_vence_no_dia_seguinte_e_nao_no_proprio_dia():
    """O último dia ainda é válido: o prazo é `até`, não `antes de`."""
    externo = pessoa(LEITURA, externo=True, acesso_expira_em=date(2026, 12, 31))
    assert not externo.acesso_vencido(hoje=date(2026, 12, 31))
    assert externo.acesso_vencido(hoje=date(2027, 1, 1))


def test_sem_papel_nao_pode_nada():
    convidado = pessoa(None)
    assert convidado.sem_autorizacao
    assert not any(convidado.pode(bandeira) for bandeira in BANDEIRAS)


def test_a_bandeira_fecha_por_padrao():
    assert pessoa(LEITURA).pode("le_inventario")
    assert not pessoa(LEITURA).pode("administra_acessos")


def test_bandeira_inexistente_e_erro_e_nao_uma_recusa_calada():
    with pytest.raises(AttributeError):
        pessoa(LEITURA).pode("bandeira_que_nao_existe")


def test_o_papel_tem_todas_as_bandeiras():
    assert all(hasattr(LEITURA, bandeira) for bandeira in BANDEIRAS)


def test_escopo_restrito_alcanca_so_as_torres_dele():
    escopo = Escopo(torres=frozenset({"t1"}))
    assert escopo.alcanca("t1")
    assert not escopo.alcanca("t2")
    assert not escopo.alcanca(None)


def test_escopo_vazio_nao_alcanca_nenhuma_torre():
    assert not Escopo().alcanca("t1")


def test_escopo_irrestrito_alcanca_qualquer_uma():
    assert Escopo.total().alcanca("t1")
    assert Escopo.total().alcanca(None)


def test_limite_vem_antes_da_autorizacao():
    """Quem ainda não foi liberado não pode repetir de graça."""
    from app.api import dependencias
    from app.configuracao import Configuracao
    from app.dominio.erros import NaoAutorizado
    from app.seguranca.limite_de_taxa import ExcessoDeRequisicoes

    convidado = pessoa(None)
    apertado = Configuracao(
        _env_file=None, limite_por_usuario_capacidade=2, limite_por_usuario_por_segundo=0.001
    )
    requisicao = type("R", (), {"query_params": {}})()

    for _ in range(2):
        with pytest.raises(NaoAutorizado):
            dependencias.obter_usuario_atual(requisicao, convidado, apertado)

    with pytest.raises(ExcessoDeRequisicoes):
        dependencias.obter_usuario_atual(requisicao, convidado, apertado)


def test_registro_de_baldes_acompanha_a_configuracao():
    """Um registro global grudaria no primeiro teto visto."""
    from app.api.dependencias import _registro_por_usuario
    from app.configuracao import Configuracao

    estreito = _registro_por_usuario(Configuracao(_env_file=None, limite_por_usuario_capacidade=1))
    largo = _registro_por_usuario(Configuracao(_env_file=None, limite_por_usuario_capacidade=999))

    assert estreito.capacidade == 1
    assert largo.capacidade == 999
    assert estreito is not largo


def test_a_dependencia_barra_quem_nao_tem_a_bandeira():
    from app.api.dependencias import exigir_bandeira
    from app.dominio.erros import NaoAutorizado

    exigir = exigir_bandeira("administra_acessos")
    assert exigir(pessoa(PLATAFORMA)).papel is PLATAFORMA
    with pytest.raises(NaoAutorizado):
        exigir(pessoa(LEITURA))
