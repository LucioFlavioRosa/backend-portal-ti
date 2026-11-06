"""Com a autenticação Entra, o exportador recebe a credencial da identidade."""

import sys
import types

from app.configuracao import Configuracao
from app.observabilidade import _ligar_azure_monitor


def _capturar(monkeypatch):
    chamadas = {}
    falso = types.ModuleType("azure.monitor.opentelemetry")
    falso.configure_azure_monitor = lambda **kw: chamadas.update(kw)
    monkeypatch.setitem(sys.modules, "azure.monitor.opentelemetry", falso)
    return chamadas


def test_entra_passa_a_credencial(monkeypatch):
    chamadas = _capturar(monkeypatch)
    sentinela = object()
    monkeypatch.setattr("app.seguranca.identidade_azure.credencial", lambda: sentinela)
    _ligar_azure_monitor(
        Configuracao(
            _env_file=None,
            applicationinsights_connection_string="InstrumentationKey=x",
            applicationinsights_authentication_string="Authorization=AAD;ClientId=y",
        )
    )
    assert chamadas["credential"] is sentinela


def test_sem_entra_nao_passa_credencial(monkeypatch):
    chamadas = _capturar(monkeypatch)
    _ligar_azure_monitor(
        Configuracao(_env_file=None, applicationinsights_connection_string="InstrumentationKey=x")
    )
    assert "credential" not in chamadas
