"""Varreduras na plataforma, V4: as regras do importador que não precisam de banco."""

from datetime import date

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import (
    LigacaoDaLinha,
    data_da_coleta,
    ligacao_da_linha,
    motivo_da_evidencia,
    uso_da_linha,
)


@pytest.mark.parametrize(
    "evidencia",
    [
        "contato: fulano.silva@empresa.com.br",
        "servidor 10.12.0.4 na VNet",
        "conexão de 2001:db8::1 no peering",
        # Montados na hora: nenhum texto com cara de chave fica escrito no código.
        "AccountKey=" + "x" * 44,
        "senha: hunter2",
        "client_secret expira em 30 dias",
        "token ghp_" + "x" * 36,
    ],
)
def test_evidencia_com_email_ip_ou_segredo_e_recusada(evidencia):
    """Cenário 18."""
    assert motivo_da_evidencia(evidencia)


@pytest.mark.parametrize(
    "evidencia",
    [
        "",
        None,
        "17 schemas, 25 jobs ativos",
        "appId 7f257308-e006-4eaf-8fc6-f40b40cfb18c com SSO",
        "versão 3.11.4 do runtime",
        "região eastus2, 3 web apps",
        "janela 10:30:15 de 04/11",
    ],
)
def test_evidencia_comum_passa(evidencia):
    assert motivo_da_evidencia(evidencia) is None


def test_evidencia_longa_e_recusada():
    assert "200" in motivo_da_evidencia("x" * 201)


def test_dados_envia_e_recebe():
    envia = ligacao_da_linha(
        '{"tipo":"dados","sentido":"envia","outro":"dtb-01","fluxo":"negocio"}'
    )
    assert envia == LigacaoDaLinha("dados", "envia", "dtb-01", None, "negocio")
    recebe = ligacao_da_linha('{"tipo":"dados","sentido":"recebe","outro":"externo:Zendesk"}')
    assert (recebe.sentido, recebe.outro, recebe.externo) == ("recebe", None, "Zendesk")


def test_infra_e_sempre_recebe():
    ok = ligacao_da_linha('{"tipo":"infra","sentido":"recebe","outro":"microsoft-entraid"}')
    assert ok.tipo == "infra"
    with pytest.raises(RegraViolada, match="recebe"):
        ligacao_da_linha('{"tipo":"infra","sentido":"envia","outro":"x"}')


def test_dependencia_invalida():
    with pytest.raises(RegraViolada, match="JSON"):
        ligacao_da_linha("dados -> x")
    with pytest.raises(RegraViolada, match="dados ou infra"):
        ligacao_da_linha('{"tipo":"para","sentido":"envia","outro":"x"}')
    with pytest.raises(RegraViolada, match="fluxo"):
        ligacao_da_linha('{"tipo":"dados","sentido":"envia","outro":"x","fluxo":"tickets"}')
    with pytest.raises(RegraViolada, match="outro"):
        ligacao_da_linha('{"tipo":"dados","sentido":"envia"}')


def test_uso_da_linha():
    m = uso_da_linha(
        '{"pessoas_que_usam":412,"acessos_30d":null,"sem_uso_90d":false}',
        "databricks",
        date(2026, 11, 4),
    )
    assert (m.pessoas_que_usam, m.acessos_30d, m.sem_uso_90d) == (412, None, False)
    assert (m.origem, m.fonte, m.medido_em) == ("varredura", "databricks", date(2026, 11, 4))
    with pytest.raises(RegraViolada):
        uso_da_linha('{"acessos_30d":-1,"sem_uso_90d":false}', "entra", date(2026, 11, 4))
    with pytest.raises(RegraViolada):
        uso_da_linha(
            '{"pessoas_que_usam":2147483648,"sem_uso_90d":false}', "entra", date(2026, 11, 4)
        )
    with pytest.raises(RegraViolada, match="sem_uso_90d"):
        uso_da_linha('{"acessos_30d":3}', "entra", date(2026, 11, 4))


def test_data_da_coleta():
    assert data_da_coleta("2026-11-04") == date(2026, 11, 4)
    with pytest.raises(RegraViolada, match="AAAA-MM-DD"):
        data_da_coleta("04/11/2026")
