"""Ajustes pós-teste no localhost, C5: o login do grupo do Entra entra com Leitura (PR 7)."""

# ruff: noqa: F401, F811

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.banco.tabelas_acesso import Papel, Usuario
from app.configuracao import obter_configuracao
from app.seguranca.oidc import Identidade
from main import app
from tests.test_acesso_http import configuracao_real
from tests.test_recusa_de_login import _cache_limpo, _chamar_callback, cliente, marca, sessao

GRUPO = "grupo-do-portal"


@pytest.fixture
def com_grupo(cliente):
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update={"entra_grupo_id": GRUPO}
    )
    return cliente


def _papel(sessao, email) -> str | None:
    u = sessao.scalars(select(Usuario).where(Usuario.email == email)).first()
    return sessao.get(Papel, u.papel_id).codigo if u and u.papel_id else None


def test_c5_membro_do_grupo_entra_com_leitura(com_grupo, sessao, marca, monkeypatch):
    email = f"membro.{marca}@exemplo.invalid"
    identidade = Identidade(
        entra_object_id=f"oid-{uuid4().hex}", email=email, nome="Membro", grupos=(GRUPO,)
    )
    r = _chamar_callback(com_grupo, monkeypatch, identidade)
    assert r.status_code in (302, 303, 307), r.text
    assert "erro=" not in r.headers["location"]
    assert _papel(sessao, email) == "leitura"


def test_c5_convidado_de_fora_entra_sem_papel(com_grupo, sessao, marca, monkeypatch):
    email = f"convidado.{marca}@exemplo.invalid"
    identidade = Identidade(
        entra_object_id=f"oid-{uuid4().hex}",
        email=email,
        nome="Convidado",
        grupos=(GRUPO,),
        externo=True,
    )
    r = _chamar_callback(com_grupo, monkeypatch, identidade)
    assert "acesso_nao_liberado" in r.headers["location"]
    assert _papel(sessao, email) is None