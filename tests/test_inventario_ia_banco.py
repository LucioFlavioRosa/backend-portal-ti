"""Banco do Inventário de Agentes de IA (IA-1): a 0040 com as fixtures reproduz `esperado.json`.

As linhas entram pelo parser de referência do pacote (`docs/handoff/inventario-ia/referencia`),
a especificação executável da leitura: o teste prova o banco e as visões, não o leitor.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError

from app.banco import tabelas_inventario_ia as t
from tests import test_e2e_postgres

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = RAIZ / "tests/fixtures/inventario_ia"
ESPERADO = json.loads((FIXTURES / "esperado.json").read_text(encoding="utf-8"))
DATA_REFERENCIA = date(2026, 11, 24)

_spec = importlib.util.spec_from_file_location(
    "parser_referencia", RAIZ / "docs/handoff/inventario-ia/referencia/parser_referencia.py"
)
parser = importlib.util.module_from_spec(_spec)
# O `dataclass` do parser procura o próprio módulo em `sys.modules`.
sys.modules[_spec.name] = parser
_spec.loader.exec_module(parser)

#: A fixture de banco da suíte: cada teste numa transação desfeita ao final.
sessao = test_e2e_postgres.sessao


def _conta(sessao) -> str:
    return sessao.execute(
        text(
            "insert into usuario (entra_object_id, email, nome) "
            "values (:oid, :email, 'Conta de teste') returning id"
        ),
        {"oid": f"oid-{uuid.uuid4().hex}", "email": f"{uuid.uuid4().hex[:8]}@exemplo.invalid"},
    ).scalar_one()


def _importacao(sessao, conta, tipo, *, ativa=True, status="concluido") -> str:
    return sessao.execute(
        text(
            "insert into ia_importacao (tipo_arquivo, nome_arquivo, blob_caminho, sha256, "
            "tamanho_bytes, data_referencia, status, ativa, enviado_por) values (:tipo, :nome, "
            ":caminho, :sha, 1, :ref, :status, :ativa, :conta) returning id"
        ),
        {
            "tipo": tipo,
            "nome": f"{tipo}.csv",
            "caminho": f"inventario-ia/teste/{tipo}",
            "sha": "0" * 64,
            "ref": DATA_REFERENCIA,
            "status": status,
            "ativa": ativa,
            "conta": conta,
        },
    ).scalar_one()


def _carregar(sessao, conta, arquivo: Path) -> None:
    resultado = parser.ler(arquivo.read_bytes(), arquivo.name)
    tabela = t.TABELA_DO_TIPO[resultado.tipo]
    colunas = {c.name for c in tabela.columns}
    sobrando = {chave for linha in resultado.linhas for chave in linha} - colunas
    assert not sobrando, f"{resultado.tipo}: colunas do parser fora da 0040: {sobrando}"
    importacao = _importacao(sessao, conta, resultado.tipo)
    linhas = [{**linha, "importacao_id": importacao} for linha in resultado.linhas]
    sessao.execute(insert(tabela), linhas)


@pytest.fixture
def carregado(sessao):
    """As nove fixtures carregadas, cada uma na sua importação ativa."""
    conta = _conta(sessao)
    for arquivo in sorted(FIXTURES.iterdir()):
        if arquivo.suffix in (".csv", ".html"):
            _carregar(sessao, conta, arquivo)
    return sessao


def _um(sessao, sql: str, **parametros):
    return sessao.execute(text(sql), parametros).scalar_one()


def test_ia_item_tem_os_onze_itens_das_fixtures(carregado):
    contagem = carregado.execute(
        text(
            "select count(*), count(*) filter (where tipo = 'Fluxo'), "
            "count(*) filter (where origem = 'fora_inventario'), count(distinct chave_item) "
            "from ia_item"
        )
    ).one()
    itens = ESPERADO["itens"]
    assert tuple(contagem) == (
        itens["total"],
        itens["fluxos"],
        itens["fora"],
        itens["chaves_distintas"],
    )


def test_os_alertas_somam_o_esperado(carregado):
    colunas = {codigo: f"al_{codigo}" for codigo in ESPERADO["alertas"]}
    colunas["marcado_desativacao"] = "al_desativacao"
    somas = {
        codigo: _um(carregado, f"select count(*) filter (where {coluna}) from ia_item")
        for codigo, coluna in colunas.items()
    }
    assert somas == ESPERADO["alertas"]


#: A ordem e as regras do gráfico de lacunas (`05-regras-de-negocio.md`), sobre os do tenant.
LACUNAS = (
    "la_sem_sensibilidade",
    "al_sem_uso",
    "la_sem_uso_antigo",
    "status = 'Draft'",
    "la_nome_repetido",
    "al_sem_dono",
    "al_sem_descricao",
    "la_sem_instrucoes",
    "al_sp_sem_dono",
)


def test_as_lacunas_contam_o_esperado(carregado):
    contagens = [
        _um(
            carregado,
            f"select count(*) filter (where {regra}) from ia_item where origem = 'tenant'",
        )
        for regra in LACUNAS
    ]
    assert contagens == [lacuna["agentes"] for lacuna in ESPERADO["lacunas"]]


def test_a_lista_dos_que_tem_uso_bate_com_a_do_pacote(carregado):
    campos = [c for c in ESPERADO["inventario_lista"][0] if c != "total_filtrado"]
    linhas = carregado.execute(
        text(
            f"select {', '.join(campos)} from ia_item "
            "where origem = 'tenant' and ultimo_uso is not null"
        )
    ).mappings()
    obtido = {linha["chave_item"]: dict(linha) for linha in linhas}
    for esperado in ESPERADO["inventario_lista"]:
        linha = obtido.pop(esperado["chave_item"])
        linha["ultimo_uso"] = linha["ultimo_uso"].isoformat()
        linha["creditos_faturados"] = float(linha["creditos_faturados"])
        assert linha == {c: esperado[c] for c in campos}
    assert not obtido


def test_o_inventario_tem_os_numeros_do_pacote(carregado):
    kpis = ESPERADO["kpis_inventario"]
    registros = _um(carregado, "select count(*) from ia_inventario_atual")
    assert registros == kpis["registros_inventario"]
    internos = _um(carregado, "select count(*) from ia_item where origem = 'tenant'")
    assert internos == kpis["internos"]
    assert (
        _um(carregado, "select count(*) from ia_item where recorte = 'confirmado'")
        == kpis["confirmados_criterio_c"]
    )
    assert _um(carregado, "select max(data_ref) from ia_item") == DATA_REFERENCIA


def test_os_creditos_da_lista_somam_o_relatorio_por_agente(carregado):
    """Risco R6 do pacote: a lista não conta créditos em dobro."""
    da_lista = _um(carregado, "select sum(creditos_faturados) from ia_item")
    do_relatorio = _um(carregado, "select sum(creditos_faturados) from ia_consumo_item")
    assert da_lista == do_relatorio == Decimal(str(ESPERADO["kpis_consumo"]["creditos_faturados"]))


def test_os_limites_das_regras_mudam_pela_transacao(carregado):
    """IA-D12: o padrão é o do pacote, e a aplicação troca na transação."""
    assert _um(carregado, "select count(*) filter (where al_consumo_alto) from ia_item") == 1
    antigos = _um(carregado, "select count(*) filter (where la_sem_uso_antigo) from ia_item")
    carregado.execute(text("select set_config('inventario_ia.consumo_alto', '100000', true)"))
    # Com 1 dia, o uso de 20/11 também fica parado em 24/11.
    carregado.execute(text("select set_config('inventario_ia.dias_parado', '1', true)"))
    assert _um(carregado, "select count(*) filter (where al_consumo_alto) from ia_item") == 0
    assert (
        _um(carregado, "select count(*) filter (where al_parado_90d) from ia_item")
        > (ESPERADO["alertas"]["parado_90d"])
    )
    # A lacuna "sem uso e criado há mais de 90 dias" é fixa (91 dias), não segue o limite.
    assert antigos == 2
    assert _um(carregado, "select count(*) filter (where la_sem_uso_antigo) from ia_item") == 2


def test_sem_inventario_ativo_nada_e_do_tenant(sessao):
    assert _um(sessao, "select count(*) from ia_item where origem <> 'fora_inventario'") == 0


def test_uma_importacao_ativa_por_tipo(sessao):
    conta = _conta(sessao)
    _importacao(sessao, conta, "consumo_agente")
    with pytest.raises(IntegrityError, match="ux_ia_importacao_ativa"):
        with sessao.begin_nested():
            _importacao(sessao, conta, "consumo_agente")


def test_so_importacao_concluida_fica_ativa(sessao):
    conta = _conta(sessao)
    with pytest.raises(IntegrityError, match="ia_importacao_ativa_concluida"):
        with sessao.begin_nested():
            _importacao(sessao, conta, "consumo_agente", status="processando")


def test_importacao_sem_tipo_nao_passa_da_validacao(sessao):
    conta = _conta(sessao)
    _importacao(sessao, conta, None, ativa=False, status="rejeitado")
    with pytest.raises(IntegrityError, match="ia_importacao_tipo_detectado"):
        with sessao.begin_nested():
            _importacao(sessao, conta, None, ativa=False, status="processando")


def test_as_linhas_saem_com_a_importacao(carregado):
    importacao = _um(
        carregado, "select id from ia_importacao where tipo_arquivo = 'inventario_agentes'"
    )
    carregado.execute(text("delete from ia_importacao where id = :id"), {"id": importacao})
    assert _um(carregado, "select count(*) from ia_agente_inventario") == 0


def _pode(sessao, tabela: str, direito: str) -> bool:
    return _um(sessao, "select has_table_privilege('painel_app', :t, :d)", t=tabela, d=direito)


CARGA = (
    "ia_agente_inventario",
    "ia_agente_declarativo_uso",
    "ia_usuario_declarativo_uso",
    "ia_usuario_agente_declarativo_uso",
    "ia_usuario_ativo",
    "ia_consumo_ambiente_dia",
    "ia_consumo_agente",
    "ia_consumo_usuario",
    "ia_classificacao_agente",
)


@pytest.mark.papeis_do_banco
def test_a_aplicacao_troca_as_linhas_de_carga(sessao):
    for tabela in CARGA:
        assert _pode(sessao, tabela, "INSERT") and _pode(sessao, tabela, "DELETE"), tabela
        assert not _pode(sessao, tabela, "UPDATE"), tabela


def _pode_mudar(sessao, tabela: str, coluna: str) -> bool:
    return _um(
        sessao,
        "select has_column_privilege('painel_app', :t, :c, 'UPDATE')",
        t=tabela,
        c=coluna,
    )


def test_o_registro_da_importacao_e_a_governanca_nao_se_apagam(sessao):
    for tabela in ("ia_importacao", "ia_agente_governanca"):
        assert not _pode(sessao, tabela, "DELETE"), tabela


@pytest.mark.papeis_do_banco
def test_da_importacao_so_muda_o_estado(sessao):
    """O arquivo, o hash e quem enviou ficam como entraram (auditoria, IA-V9)."""
    for coluna in ("status", "ativa", "tipo_arquivo", "erros", "processado_em"):
        assert _pode_mudar(sessao, "ia_importacao", coluna), coluna
    for coluna in ("id", "sha256", "blob_caminho", "nome_arquivo", "enviado_por", "enviado_em"):
        assert not _pode_mudar(sessao, "ia_importacao", coluna), coluna


@pytest.mark.papeis_do_banco
def test_a_governanca_muda_sem_trocar_de_chave(sessao):
    assert _pode_mudar(sessao, "ia_agente_governanca", "responsavel_email")
    assert _pode_mudar(sessao, "ia_agente_governanca", "versao")
    assert not _pode_mudar(sessao, "ia_agente_governanca", "chave_item")


def test_nenhuma_visao_mostra_as_instrucoes(sessao):
    """IA-D3: a API lê as visões, e as instruções dos agentes nunca saem."""
    colunas = sessao.execute(
        text(
            "select c.table_name, c.column_name from information_schema.columns c "
            "join information_schema.views v using (table_schema, table_name) "
            r"where c.table_schema = 'public' and c.table_name like 'ia\_%'"
        )
    ).all()
    assert {tabela for tabela, _ in colunas} == {
        "ia_inventario_atual",
        "ia_consumo_item",
        "ia_item",
    }
    assert not [tabela for tabela, coluna in colunas if coluna == "instrucoes"]
    assert ("ia_item", "tem_instrucoes") in colunas


@pytest.mark.papeis_do_banco
def test_a_aplicacao_nao_le_as_sequences_do_inventario(sessao):
    """A identidade só precisa de `usage`; `select` deixaria ler o valor da sequence."""
    for sequence in ("ia_agente_evento_id_seq", "ia_consumo_agente_id_seq"):
        assert _um(sessao, "select has_sequence_privilege('painel_app', :s, 'USAGE')", s=sequence)
        assert not _um(
            sessao, "select has_sequence_privilege('painel_app', :s, 'SELECT')", s=sequence
        )


@pytest.mark.papeis_do_banco
def test_o_historico_da_governanca_so_cresce(sessao):
    assert _pode(sessao, "ia_agente_evento", "INSERT")
    assert not _pode(sessao, "ia_agente_evento", "UPDATE")
    assert not _pode(sessao, "ia_agente_evento", "DELETE")


@pytest.mark.papeis_do_banco
def test_as_visoes_sao_so_leitura(sessao):
    for visao in ("ia_inventario_atual", "ia_consumo_item", "ia_item"):
        assert _pode(sessao, visao, "SELECT"), visao
        assert not _pode(sessao, visao, "INSERT"), visao


def test_so_o_superusuario_governa_e_importa_agentes(sessao):
    bandeiras = dict(
        sessao.execute(
            text(
                "select codigo, governa_agentes_ia and importa_agentes_ia from papel "
                "where codigo in ('superusuario', 'comum')"
            )
        ).all()
    )
    assert bandeiras == {"superusuario": True, "comum": False}
    assert not _um(
        sessao,
        "select count(*) from papel where codigo not in ('superusuario') "
        "and (governa_agentes_ia or importa_agentes_ia)",
    )


def test_classificacao_repetida_nao_repete_o_item(carregado):
    """R6: duas classificações para o mesmo agente não dobram o item nem os créditos."""
    carregado.execute(
        text(
            "insert into ia_classificacao_agente "
            "(importacao_id, agent_id_canonico, title_id, agent_id_consumo, grupo_criterio_c) "
            "select importacao_id, agent_id_canonico || '-copia', title_id, agent_id_consumo, "
            "grupo_criterio_c from ia_classificacao_agente"
        )
    )
    assert _um(carregado, "select count(*) from ia_item") == ESPERADO["itens"]["total"]
    assert _um(carregado, "select sum(creditos_faturados) from ia_item") == _um(
        carregado, "select sum(creditos_faturados) from ia_consumo_item"
    )


@pytest.mark.papeis_do_banco
def test_a_aplicacao_nao_le_a_coluna_das_instrucoes(sessao):
    """IA-D3 no banco: a leitura é por coluna e `instrucoes` fica de fora."""
    sql = "select has_column_privilege('painel_app', :t, :c, 'SELECT')"
    assert not _um(sessao, sql, t="ia_agente_inventario", c="instrucoes")
    assert _um(sessao, sql, t="ia_agente_inventario", c="nome")
