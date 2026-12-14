"""As migrations trazem só definições do sistema: nenhum dado de negócio."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.test_e2e_postgres import SERVIDOR, aplicar_migrations

#: Preenchidas por migration. Toda outra tabela nasce vazia.
COM_DEFINICOES = {
    "papel",
    "natureza", "modelo_gestao", "camada_arquitetura", "hospedagem", "situacao_ativo",
    "criticidade", "tolerancia_parada", "profundidade", "tipo_tecnologia", "radar",
    "termo_de_tecnologia", "palavra_de_ativo", "termo_do_glossario",
    "bloco_de_capability", "funcao",
    "pergunta", "pergunta_dispensa", "pergunta_variante", "camada_da_ficha",
    "provedor_por_resposta",
    "tipo_de_identificador",
    # A restrição antiga das perguntas (0039), para a reversão.
    "pergunta_restricao_anterior",
}
BANCO_VAZIO = "painel_tecnologia_vazio"


@pytest.fixture(scope="module")
def banco_novo():
    """Um banco só deste teste: outros testes podem ter gravado no banco comum."""
    servidor = make_url(SERVIDOR)
    administrativo = create_engine(servidor.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with administrativo.connect() as conexao:
        conexao.execute(text(f'drop database if exists "{BANCO_VAZIO}" with (force)'))
        conexao.execute(text(f'create database "{BANCO_VAZIO}"'))
    engine = create_engine(servidor.set(database=BANCO_VAZIO))
    aplicar_migrations(engine)
    yield engine
    engine.dispose()
    with administrativo.connect() as conexao:
        conexao.execute(text(f'drop database "{BANCO_VAZIO}" with (force)'))
    administrativo.dispose()


def test_so_as_definicoes_tem_linhas(banco_novo):
    with banco_novo.connect() as conexao:
        tabelas = list(
            conexao.scalars(
                text(
                    "select table_name from information_schema.tables "
                    "where table_schema = 'public' and table_type = 'BASE TABLE'"
                )
            )
        )
        com_linhas = {
            t for t in tabelas if conexao.scalar(text(f'select count(*) from "{t}"')) > 0
        }
    assert {
        "papel", "usuario", "usuario_escopo", "acesso_log", "usuario_auditoria",
        "torre", "n2", "area", "pessoa",
        "ativo", "ativo_area", "ativo_hospedagem", "ativo_funcao", "triagem",
        "ativo_auditoria", "ativo_evento", "resposta", "evidencia",
    "dependencia", "ativo_impacto_funcao",
    "tecnologia", "ativo_tecnologia", "excecao_de_tecnologia",
    "divergencia_resolvida", "selo_aprovacao", "selo_quebra", "pedido_de_reclassificacao",
    } <= set(tabelas)
    assert com_linhas == COM_DEFINICOES


def test_os_perfis_do_portal_e_os_papeis_antigos_inativos(banco_novo):
    with banco_novo.connect() as conexao:
        papeis = dict(conexao.execute(text("select codigo, ativo from papel")).tuples().all())
    assert papeis == {
        "superusuario": True, "comum": True, "owner": True,
        "leitura": False, "responsavel": False, "gestor_torre": False, "levantamento": False,
        "arquitetura": False, "catalogo": False, "plataforma": False,
    }
