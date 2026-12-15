"""Sair encerra a sessão também no servidor (auditoria de segurança de 25/11/2026)."""

# ruff: noqa: F401, F811

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.dominio.identidade import UsuarioAtual
from app.seguranca import sessao_assinada
from tests.test_acesso_http import (
    SEGREDO,
    _cache_limpo,
    cliente,
    cookie_de,
    sessao,
    usuario,
)
from tests.test_papel_restrito import _dois_usuarios, engine_restrito, sessao_restrita


def _entrar(cliente, cookie):
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, cookie)
    return sessao_assinada.ler(cookie, SEGREDO).csrf


def test_copia_do_cookie_nao_vale_depois_de_sair(cliente, usuario):
    copia = cookie_de(usuario.id)
    token = _entrar(cliente, copia)
    assert cliente.get("/api/eu").status_code == 200

    assert cliente.post("/api/auth/logout", headers={"X-CSRF-Token": token}).status_code == 204

    cliente.cookies.clear()
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, copia)
    assert cliente.get("/api/eu").status_code == 401


def test_entrar_de_novo_depois_de_sair_funciona(cliente, usuario):
    token = _entrar(cliente, cookie_de(usuario.id))
    cliente.post("/api/auth/logout", headers={"X-CSRF-Token": token})
    time.sleep(0.01)

    cliente.cookies.clear()
    _entrar(cliente, cookie_de(usuario.id))
    assert cliente.get("/api/eu").status_code == 200


def test_logout_forjado_sem_token_nao_encerra_nada(cliente, usuario):
    cookie = cookie_de(usuario.id)
    _entrar(cliente, cookie)
    assert cliente.post("/api/auth/logout").status_code == 403
    assert cliente.get("/api/eu").status_code == 200


def test_o_cookie_carrega_quando_foi_emitido():
    antes = int(time.time() * 1000)
    cookie = sessao_assinada.assinar(sessao_assinada.nova_sessao(uuid4()), SEGREDO)
    s = sessao_assinada.ler(cookie, SEGREDO)
    assert s.emitida_em_ms >= antes


def test_cookie_de_antes_desta_versao_conta_como_emitido_em_zero():
    """Sem o campo `i`: segue valendo até a pessoa sair, e cai na primeira saída."""
    s = sessao_assinada.nova_sessao(uuid4())
    corpo = sessao_assinada._codificar(
        {"u": str(s.usuario_id), "e": s.expira_em, "c": s.csrf, "t": s.tipo}
    )
    antigo = f"{corpo}.{sessao_assinada._assinatura(corpo, SEGREDO)}"
    assert sessao_assinada.ler(antigo, SEGREDO).emitida_em_ms == 0


def test_regra_do_encerramento():
    agora = datetime.now(UTC)
    u = UsuarioAtual(id=uuid4(), nome="P", email="p@exemplo.invalid", papel=None)
    assert not u.sessao_encerrada(0)

    saiu = UsuarioAtual(
        id=uuid4(), nome="P", email="p@exemplo.invalid", papel=None, sessoes_validas_desde=agora
    )
    ms = int(agora.timestamp() * 1000)
    assert saiu.sessao_encerrada(ms - 1)
    assert not saiu.sessao_encerrada(ms)
    assert not saiu.sessao_encerrada(int((agora + timedelta(seconds=1)).timestamp() * 1000))


@pytest.mark.papeis_do_banco
def test_a_aplicacao_encerra_a_propria_sessao(sessao_restrita):
    """Sair grava `sessoes_validas_desde` (0037); a conta restrita precisa poder."""
    _, alvo = _dois_usuarios(sessao_restrita)
    sessao_restrita.execute(
        text("update usuario set sessoes_validas_desde = now() where id = :a"), {"a": alvo}
    )
