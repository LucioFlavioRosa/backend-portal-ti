"""A API lê o ConfigMap do AKS da Aegea (`k8s/app/app.yaml` do `portaldetecnologia-iac`).

O ConfigMap é um modelo comum a todos os apps da plataforma, e o time do portal não escreve nele.
Estes testes usam os nomes e os valores que o `render.sh` de lá gera para o DEV.
"""

from __future__ import annotations

import pytest

from app.configuracao import Configuracao
from app.seguranca.verificacao_de_producao import conferir

#: O que o `render.sh` da Aegea gera para o DEV, mais o que o Workload Identity injeta.
CONFIGMAP_DEV = {
    "AMBIENTE": "dev",
    "PUBLIC_URL": "https://dev-portaldetecnologia.aegea.com.br",
    "PGHOST": "psql-portaldetecnologia-dev-use2-01.postgres.database.azure.com",
    "PGDATABASE": "portaldetecnologia",
    "PGUSER": "id-portaldetecnologia-dev-use2-01",
    "PGSSLMODE": "require",
    "BLOB_ENDPOINT": "https://stgportaltecdev.blob.core.windows.net/",
    "AZURE_TENANT_ID": "tenant-da-aegea",
    "AZURE_CLIENT_ID": "id-da-identidade",
}


@pytest.fixture
def configmap(monkeypatch):
    for nome, valor in CONFIGMAP_DEV.items():
        monkeypatch.setenv(nome, valor)
    return monkeypatch


def test_o_banco_vem_das_variaveis_pg_sem_senha(configmap):
    c = Configuracao(_env_file=None)

    assert c.banco_url == (
        "postgresql+psycopg2://id-portaldetecnologia-dev-use2-01@"
        "psql-portaldetecnologia-dev-use2-01.postgres.database.azure.com:5432/"
        "portaldetecnologia?sslmode=require"
    )


def test_o_banco_e_reconhecido_como_do_azure(configmap):
    """É o que faz a sessão pôr o token do Entra no lugar da senha."""
    from sqlalchemy.engine import make_url

    from app.banco.sessao import _e_postgres_do_azure

    assert _e_postgres_do_azure(make_url(Configuracao(_env_file=None).banco_url))


def test_blob_e_tenant_vem_dos_nomes_da_aegea(configmap):
    c = Configuracao(_env_file=None)

    assert c.blob_url == "https://stgportaltecdev.blob.core.windows.net/"
    assert c.blob_contenedor == "anexos"
    assert c.entra_tenant_id == "tenant-da-aegea"


def test_enderecos_saem_do_public_url(configmap):
    c = Configuracao(_env_file=None)

    assert c.url_do_front == "https://dev-portaldetecnologia.aegea.com.br"
    assert c.entra_redirect_uri == ("https://dev-portaldetecnologia.aegea.com.br/api/auth/callback")
    assert c.origens_permitidas == ["https://dev-portaldetecnologia.aegea.com.br"]


@pytest.mark.parametrize("ambiente", ["dev", "hml", "prd"])
def test_os_ambientes_da_aegea_sao_publicados(configmap, ambiente):
    configmap.setenv("AMBIENTE", ambiente)
    c = Configuracao(_env_file=None)

    assert c.producao
    assert c.migrar_ao_subir
    assert c.auth_mock is False


@pytest.mark.parametrize(
    ("ambiente", "client_id"),
    [
        ("dev", "c49b0166-9b92-4711-939b-bb1aa2688f49"),
        ("hml", "570c0ce1-e0b6-44a2-998f-6505da26ba14"),
        ("prd", "7da5785a-20fd-4294-80a5-48338ffbea8a"),
    ],
)
def test_cada_ambiente_usa_o_seu_app_registration(configmap, ambiente, client_id):
    """O ConfigMap não traz o Client ID: ele sai do `AMBIENTE`."""
    configmap.setenv("AMBIENTE", ambiente)
    c = Configuracao(_env_file=None)

    assert c.entra_client_id == client_id
    assert c.sso_ligado is True


def test_o_client_id_nao_se_confunde_com_o_da_identidade(configmap):
    """`AZURE_CLIENT_ID` é a managed identity, que o Workload Identity injeta."""
    assert Configuracao(_env_file=None).entra_client_id != CONFIGMAP_DEV["AZURE_CLIENT_ID"]


def test_client_id_explicito_vence_o_do_codigo(configmap):
    configmap.setenv("ENTRA_CLIENT_ID", "outro-app-registration")

    assert Configuracao(_env_file=None).entra_client_id == "outro-app-registration"


def test_sem_tenant_o_sso_fica_desligado(configmap):
    configmap.delenv("AZURE_TENANT_ID")

    assert Configuracao(_env_file=None).sso_ligado is False


def test_o_configmap_sobe_sem_recusa(configmap):
    """O segredo é o que `_preparar_o_banco` põe na subida, lido do banco."""
    c = Configuracao(_env_file=None)
    c.sessao_secreta = "s" * 64

    avisos = {a.campo for a in conferir(c)}

    assert "ENTRA_TENANT_ID / ENTRA_CLIENT_ID" not in avisos


def test_o_teto_de_envio_acompanha_o_ingress_da_aegea(configmap):
    """O ingress corta em 50 MB com 413 antes de o pedido chegar aqui."""
    assert Configuracao(_env_file=None).blob_tamanho_maximo == 50 * 1024 * 1024


def test_fora_da_aegea_os_padroes_da_aegea_nao_valem(configmap):
    """No Container Apps (`producao`), cliente do SSO, contêiner e teto vêm da infra deles."""
    configmap.setenv("AMBIENTE", "producao")
    c = Configuracao(_env_file=None)

    assert c.entra_client_id is None
    assert c.blob_contenedor == "arquivos"
    assert c.blob_tamanho_maximo == 500 * 1024 * 1024
    assert not c.migrar_ao_subir


@pytest.mark.parametrize(("ambiente", "pasta"), [
    ("dev", "migrations_aegea"), ("hml", "migrations_aegea"), ("prd", "migrations_aegea"),
    ("producao", "migrations"), ("desenvolvimento", "migrations"),
])
def test_cada_ambiente_aplica_as_suas_migrations(ambiente, pasta):
    from app.banco.migrar import pasta_das_migrations

    assert pasta_das_migrations(ambiente).name == pasta


def test_valor_explicito_vence_o_configmap(configmap):
    configmap.setenv("BANCO_URL", "postgresql+psycopg2://outro@host/base?sslmode=require")
    configmap.setenv("BLOB_CONTENEDOR", "arquivos")
    configmap.setenv("AUTH_MOCK", "true")

    c = Configuracao(_env_file=None)

    assert c.banco_url == "postgresql+psycopg2://outro@host/base?sslmode=require"
    assert c.blob_contenedor == "arquivos"
    assert c.auth_mock is True


def test_sem_configmap_nada_muda():
    """O desenvolvimento local segue com os padrões de sempre."""
    c = Configuracao(_env_file=None)

    assert c.ambiente == "desenvolvimento"
    assert not c.producao
    assert not c.migrar_ao_subir
    assert c.blob_contenedor == "arquivos"
    assert c.blob_tamanho_maximo == 500 * 1024 * 1024
    assert "localhost" in c.banco_url


def test_a_sonda_do_aks_responde():
    from fastapi.testclient import TestClient

    from main import criar_app

    cliente = TestClient(criar_app())

    for caminho in ("/api/health", "/api/saude"):
        resposta = cliente.get(caminho)
        assert resposta.status_code == 200, caminho
        assert resposta.json()["situacao"] == "ok"
