"""A configuração não tem onde guardar senha, chave ou client secret."""

import pytest

from app.configuracao import Configuracao
from app.seguranca.verificacao_de_producao import ConfiguracaoInsegura, conferir


def _producao(**campos):
    base = dict(
        ambiente="producao",
        auth_mock=False,
        sso_ligado=True,
        entra_tenant_id="t",
        entra_client_id="c",
        azure_client_id="id-back",
        sessao_secreta="x" * 40,
        origens_permitidas=["https://portal.exemplo.invalid"],
        banco_url="postgresql+psycopg2://id-back@servidor.exemplo.invalid/b?sslmode=require",
        proxies_confiaveis=2,
        docs_publicos=False,
        applicationinsights_connection_string="InstrumentationKey=x",
    )
    return Configuracao(_env_file=None, **(base | campos))


def test_nenhum_campo_guarda_segredo():
    suspeitos = [
        nome
        for nome in Configuracao.model_fields
        if any(p in nome for p in ("senha", "password", "chave", "client_secret"))
    ]
    assert suspeitos == []


def test_producao_sobe_sem_segredo(monkeypatch):
    monkeypatch.delenv("ENTRA_CLIENT_SECRET", raising=False)
    conferir(_producao())


def test_segredo_presente_recusa_subir(monkeypatch):
    monkeypatch.setenv("ENTRA_CLIENT_SECRET", "valor")
    with pytest.raises(ConfiguracaoInsegura, match="ENTRA_CLIENT_SECRET"):
        conferir(_producao())


def test_segredo_vazio_tambem_recusa(monkeypatch):
    monkeypatch.setenv("ENTRA_CLIENT_SECRET", "")
    with pytest.raises(ConfiguracaoInsegura, match="ENTRA_CLIENT_SECRET"):
        conferir(_producao())


def test_producao_exige_a_identidade_do_conteiner(monkeypatch):
    monkeypatch.delenv("ENTRA_CLIENT_SECRET", raising=False)
    with pytest.raises(ConfiguracaoInsegura, match="AZURE_CLIENT_ID"):
        conferir(_producao(azure_client_id=None))
