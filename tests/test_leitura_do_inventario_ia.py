"""Leitura dos arquivos do Inventário de Agentes de IA (IA-2): CA-02 a CA-04 e o parser do pacote.

Só fixtures sintéticas. O parser de referência (`docs/handoff/inventario-ia/referencia`) é a
especificação executável: as linhas lidas das fixtures têm de ser as mesmas que ele devolve.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.dominio import arquivos_do_inventario_ia as arquivos
from app.dominio import conversoes_do_inventario_ia as conv
from app.dominio import leitura_do_inventario_ia as leitura
from app.dominio.leitura_do_inventario_ia import (
    ArquivoRecusado,
    avaliar,
    ler,
)

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = RAIZ / "tests/fixtures/inventario_ia"
ESPERADO = json.loads((FIXTURES / "esperado.json").read_text(encoding="utf-8"))
ARQUIVOS = sorted(f for f in FIXTURES.iterdir() if f.suffix in (".csv", ".html"))
LIMITE_DOS_TESTES = Decimal("0.25")

_spec = importlib.util.spec_from_file_location(
    "parser_referencia", RAIZ / "docs/handoff/inventario-ia/referencia/parser_referencia.py"
)
parser = importlib.util.module_from_spec(_spec)
# O `dataclass` do parser procura o próprio módulo em `sys.modules`.
sys.modules[_spec.name] = parser
_spec.loader.exec_module(parser)


def _como_o_parser(valor: object) -> object:
    if isinstance(valor, date | datetime):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return float(valor)
    return valor


def _csv(*linhas: str) -> bytes:
    return ("\n".join(linhas) + "\n").encode("utf-8-sig")


CABECALHO_ATIVOS = "User Principal Name,Total Agents Used,Total Sessions,Last Activity Date"


# -- o mesmo que o parser do pacote, arquivo por arquivo --------------------------------------


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda f: f.stem)
def test_le_as_fixtures_como_o_parser_de_referencia(arquivo):
    referencia = parser.ler(arquivo.read_bytes(), arquivo.name)
    lido = ler(arquivo.read_bytes())

    assert lido.tipo == referencia.tipo == arquivo.stem
    linhas = [{k: _como_o_parser(v) for k, v in linha.items()} for linha in lido.linhas]
    assert linhas == referencia.linhas
    assert [r.linha for r in lido.rejeitadas] == [r["linha"] for r in referencia.rejeitadas]
    assert [(a.codigo, a.linhas) for a in lido.avisos] == [
        (a["codigo"], a["linhas"]) for a in referencia.avisos
    ]


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda f: f.stem)
def test_os_numeros_de_cada_arquivo_batem_com_o_esperado(arquivo):
    esperado = ESPERADO["arquivos"][arquivo.stem]
    lido = ler(arquivo.read_bytes())
    periodo = [_como_o_parser(lido.periodo_inicio), _como_o_parser(lido.periodo_fim)]
    assert len(lido.linhas) == esperado["linhas_importadas"]
    assert len(lido.rejeitadas) == esperado["linhas_rejeitadas"]
    assert periodo == esperado["periodo"]


# -- CA-02: o tipo sai do conteúdo ------------------------------------------------------------


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda f: f.stem)
def test_o_tipo_sai_do_conteudo_e_nao_do_nome(arquivo):
    assert ler(arquivo.read_bytes()).tipo == arquivo.stem


def test_colunas_fora_de_ordem_e_a_mais_nao_mudam_o_tipo():
    conteudo = _csv(
        "Extra,Last Activity Date,Total Sessions,Total Agents Used,User Principal Name",
        "x,24/11/2026 14:56:16,3,1,pessoa@exemplo.invalid",
    )
    lido = ler(conteudo)
    assert lido.tipo == "usuarios_ativos"
    assert lido.linhas[0]["sessoes"] == 3


def test_declarativos_por_usuario_e_agente_vem_antes_do_por_agente():
    """Os dois têm as colunas do por agente; a ordem da detecção decide (`03`, Detecção)."""
    ordem = [especificacao.tipo for especificacao in arquivos.ESPECIFICACOES_CSV]
    assert ordem.index("declarativos_usuarios_agentes") < ordem.index("declarativos_agentes")


# -- CA-03: cabeçalho desconhecido é recusado, com o motivo ---------------------------------


@pytest.mark.parametrize(
    "conteudo",
    [
        _csv("coluna,outra", "1,2"),
        "Nome;Valor\n".encode("latin-1") + "ação;1\n".encode("latin-1"),
        b"<!DOCTYPE html><html><body>sem dados</body></html>",
        b"",
    ],
    ids=["cabecalho_desconhecido", "fora_do_utf8", "html_sem_bloco", "vazio"],
)
def test_arquivo_nao_reconhecido_e_recusado_com_motivo(conteudo):
    with pytest.raises(ArquivoRecusado, match="Não reconheci") as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "tipo_nao_reconhecido"


def test_tipo_informado_diferente_do_detectado_e_recusado():
    conteudo = (FIXTURES / "consumo_agente.csv").read_bytes()
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo, tipo_informado="consumo_usuario")
    assert recusa.value.motivo == "tipo_divergente"
    assert ler(conteudo, tipo_informado="consumo_agente").tipo == "consumo_agente"


def test_html_sem_o_bloco_dos_recortados_e_recusado():
    conteudo = b'<!DOCTYPE html><script id="mainData" type="application/json">[]</script></html>'
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "bloco_json_ausente"


def test_html_com_o_bloco_sem_o_tipo_json_e_base360_sem_bloco():
    conteudo = (
        b'<!DOCTYPE html><script id="mainData">[]</script>'
        b'<script id="cutData" type="application/json">[]</script>'
    )
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "bloco_json_ausente"


def test_html_com_json_quebrado_e_recusado():
    conteudo = (
        b'<!DOCTYPE html><script id="mainData" type="application/json">[{</script>'
        b'<script id="cutData" type="application/json">[]</script>'
    )
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "bloco_json_ausente"


def test_objeto_que_nao_e_registro_no_html_vira_linha_rejeitada():
    conteudo = (
        b'<!DOCTYPE html><script id="mainData" type="application/json">'
        b'[{"Agent_ID_Canonico": "a1", "Title_ID": "T_1"}, 7]</script>'
        b'<script id="cutData" type="application/json">[{"Nome": "sem chave"}]</script>'
    )
    lido = ler(conteudo)
    assert [linha["agent_id_canonico"] for linha in lido.linhas] == ["a1"]
    assert [(r.linha, r.motivo) for r in lido.rejeitadas] == [
        (2, "registro que não é objeto"),
        (3, "coluna Agent_ID_Canonico vazia"),
    ]


def test_html_fora_do_utf8_ainda_e_lido():
    conteudo = (
        b'<!DOCTYPE html>\xff<script id="mainData" type="application/json">'
        b'[{"Agent_ID_Canonico": "a1"}]</script>'
        b'<script id="cutData" type="application/json">[]</script>'
    )
    assert len(ler(conteudo).linhas) == 1


# -- CA-04: rejeição dentro do limite pede confirmação --------------------------------------


def test_usuarios_ativos_pedem_confirmacao_com_o_limite_de_25_por_cento():
    lido = ler((FIXTURES / "usuarios_ativos.csv").read_bytes())
    avaliacao = avaliar(lido, LIMITE_DOS_TESTES)

    assert avaliacao == ("linhas_rejeitadas", "data_dia_mes_trocados")
    assert [(a.codigo, a.linhas) for a in lido.avisos] == [("data_dia_mes_trocados", 2)]
    assert len(lido.rejeitadas) == 1
    assert len(lido.linhas) == 4


def test_usuarios_ativos_sao_recusados_com_o_limite_padrao_de_5_por_cento():
    lido = ler((FIXTURES / "usuarios_ativos.csv").read_bytes())
    with pytest.raises(ArquivoRecusado) as recusa:
        avaliar(lido)
    assert recusa.value.motivo == "muitas_linhas_rejeitadas"


def test_arquivo_sem_linha_valida_e_recusado():
    with pytest.raises(ArquivoRecusado) as recusa:
        avaliar(ler(_csv(CABECALHO_ATIVOS)))
    assert recusa.value.motivo == "arquivo_vazio"


def test_arquivo_sem_aviso_nem_rejeicao_segue_direto():
    lido = ler((FIXTURES / "consumo_agente.csv").read_bytes())
    assert avaliar(lido) == ()


def test_aviso_que_nao_pede_confirmacao_so_fica_registrado():
    lido = ler((FIXTURES / "consumo_usuario.csv").read_bytes())
    assert [(a.codigo, a.pede_confirmacao) for a in lido.avisos] == [("consumo_sem_usuario", False)]
    assert avaliar(lido) == ()


# -- linhas rejeitadas: número e motivo, nunca o conteúdo -------------------------------------


def test_linha_truncada_e_rejeitada_e_nao_derruba_o_arquivo():
    """IA-V12: o parser do pacote quebraria com `KeyError` aqui."""
    lido = ler(
        _csv(
            CABECALHO_ATIVOS,
            "pessoa@exemplo.invalid,1,3,24/11/2026 14:56:16",
            "truncada@exemplo.invalid,1",
        )
    )
    assert len(lido.linhas) == 1
    assert [(r.linha, r.motivo) for r in lido.rejeitadas] == [
        (3, "número de colunas diferente do cabeçalho")
    ]


def test_o_motivo_da_rejeicao_nao_repete_o_valor_da_celula():
    lido = ler(_csv(CABECALHO_ATIVOS, "pessoa@exemplo.invalid,1,3,quando@exemplo.invalid"))
    (rejeitada,) = lido.rejeitadas
    assert rejeitada.motivo == "valor inválido na coluna Last Activity Date"
    assert "@" not in rejeitada.motivo


def test_chave_vazia_ou_repetida_rejeita_a_linha():
    lido = ler(
        _csv(
            CABECALHO_ATIVOS,
            "pessoa@exemplo.invalid,1,3,24/11/2026 14:56:16",
            "PESSOA@exemplo.invalid,2,4,24/11/2026 14:56:16",
            ",1,1,24/11/2026 14:56:16",
        )
    )
    assert len(lido.linhas) == 1
    assert [r.motivo for r in lido.rejeitadas] == [
        "repete a chave de outra linha (User Principal Name)",
        "coluna User Principal Name vazia",
    ]


def test_consumo_sem_agente_e_rejeitado():
    cabecalho = (FIXTURES / "consumo_agente.csv").read_bytes().decode("utf-8-sig").splitlines()[0]
    colunas = cabecalho.split(",")
    vazia = ",".join("" if c == "Agent Id" else "1" for c in colunas)
    lido = ler(_csv(cabecalho, vazia))
    assert [r.motivo for r in lido.rejeitadas] == ["coluna Agent Id vazia"]


def test_sem_data_completa_a_data_curta_vale_como_dia_e_mes_trocados():
    lido = ler(_csv(CABECALHO_ATIVOS, "pessoa@exemplo.invalid,1,3,2026-05-11"))
    (linha,) = lido.linhas
    assert linha["ultima_atividade"] == datetime(2026, 11, 5)
    assert linha["data_corrigida"] is True


def test_sensibilidade_vazia_em_todos_avisa():
    lido = ler((FIXTURES / "inventario_agentes.csv").read_bytes())
    assert [(a.codigo, a.linhas) for a in lido.avisos] == [("sensibilidade_vazia", 8)]


# -- as conversões e a especificação ----------------------------------------------------------


def test_conversoes_dos_exports():
    assert conv.guid(conv.GUID_NULO) is None
    assert conv.guid(" ABC ") == "abc"
    assert conv.decimal_com_ponto("6.78%") == Decimal("6.78")
    assert conv.creditos("") == Decimal(0)
    assert conv.contagem_com_milhar("2.587") == 2587
    assert conv.lista(" a; ;b ") == ["a", "b"]
    assert conv.data_por_extenso("5 de nov. de 2026") == date(2026, 11, 5)
    assert conv.extras({"Tags": " ", "Suggested Prompts": "x"}) == {"Suggested Prompts": "x"}
    assert conv.momento_utc("") is None


@pytest.mark.parametrize(
    ("conversao", "valor"),
    [
        (conv.data_por_extenso, "5 de xyz. de 2026"),
        (conv.lista_json, '{"nome": "x"}'),
        (conv.data_americana, "2026-05-29"),
    ],
)
def test_conversao_que_nao_converte_levanta_value_error(conversao, valor):
    with pytest.raises(ValueError):
        conversao(valor)


def test_data_curta_fora_da_janela_e_rejeitada():
    janela = conv.janela_das_atividades(["24/11/2026 14:56:16"])
    with pytest.raises(ValueError, match="fora da janela"):
        conv.atividade("2020-01-02", janela)
    with pytest.raises(ValueError, match="formato"):
        conv.atividade("ontem", janela)


@pytest.mark.parametrize(
    "texto", ["nome | Name", "nome | Name | conversao_que_nao_existe"], ids=["partes", "conversao"]
)
def test_especificacao_com_linha_errada_nao_carrega(texto):
    with pytest.raises(ValueError):
        arquivos.tabela(texto)


def test_toda_especificacao_tem_um_tipo_da_migration():
    """Os nove tipos do `check` de `ia_importacao.tipo_arquivo` (migration 0040)."""
    assert set(arquivos.ESPECIFICACOES) == set(ESPERADO["arquivos"])


#: Seções de especificação mal escritas e o erro que cada uma dá ao carregar.
MAL_ESCRITAS = {
    "aviso": ('[x]\nassinatura = ["A"]\ncolunas = "a | A | texto"\navisos = ["nada"]', KeyError),
    "sem_assinatura": ('[x]\ncolunas = "a | A | texto"', KeyError),
    "toml": ("[x\n", ValueError),
}


@pytest.mark.parametrize(("texto", "erro"), MAL_ESCRITAS.values(), ids=MAL_ESCRITAS.keys())
def test_especificacao_mal_escrita_nao_carrega(texto, erro):
    with pytest.raises(erro):
        arquivos.carregar_especificacoes(texto)


def test_rejeicao_dentro_do_limite_padrao_pede_confirmacao():
    """06, regra 5: linhas rejeitadas acima de zero e até 5% pedem confirmação."""
    linhas = [f"p{n}@exemplo.invalid,1,3,24/11/2026 14:56:16" for n in range(20)]
    lido = ler(_csv(CABECALHO_ATIVOS, *linhas, "ruim@exemplo.invalid,1,3,amanha"))
    assert avaliar(lido) == ("linhas_rejeitadas",)


def test_data_curta_fora_da_janela_trocada_vale_como_ano_mes_dia():
    """03, 3.3, passo 3: como AAAA-DD-MM é 11/05, fora da janela; como AAAA-MM-DD, 05/11."""
    lido = ler(
        _csv(
            CABECALHO_ATIVOS,
            "a@exemplo.invalid,1,3,24/11/2026 14:56:16",
            "b@exemplo.invalid,1,3,2026-11-05",
        )
    )
    assert lido.linhas[1]["ultima_atividade"] == datetime(2026, 11, 5)
    assert lido.linhas[1]["data_corrigida"] is True


def test_colunas_sem_uso_preenchidas_vao_para_colunas_extras():
    lido = ler(
        _csv(
            "Title ID,Name,Status,Date created,Last Modified,Publisher Type,Bot Id,Platform,"
            "Creator UPN,Tags,Suggested Prompts",
            "T_1,Agente,Available,,,Shared,,Copilot Studio,,rotulo,",
        )
    )
    assert lido.linhas[0]["colunas_extras"] == {"Tags": "rotulo"}


def test_valor_que_nao_e_texto_no_base360_vira_json():
    conteudo = (
        b'<!DOCTYPE html><script id="mainData" type="application/json">'
        b'[{"Agent_ID_Canonico": "a1", "Nome": ["x", 2]}]</script>'
        b'<script id="cutData" type="application/json">[]</script>'
    )
    assert ler(conteudo).linhas[0]["nome"] == '["x", 2]'


def test_coluna_exigida_ausente_rejeita_as_linhas():
    """Como o parser: sem `Entitled Quantity`, a linha não vira zero calado."""
    lido = ler(
        _csv(
            "BillingPlan Id,Environment Id,Capacity Type,Prepaid Consumed Quantity,Usage Date",
            "p,amb,Mensagens,10,5/29/2026 12:00:00 AM",
        )
    )
    assert [r.motivo for r in lido.rejeitadas] == ["coluna BillingPlan Name ausente no arquivo"]


def test_inventario_sem_coluna_opcional_segue():
    lido = ler(
        _csv(
            "Title ID,Name,Status,Date created,Last Modified,Publisher Type,Bot Id,Platform,"
            "Creator UPN",
            "T_1,Agente,Available,2026-11-01 10:00:00Z,2026-11-02 10:00:00Z,Shared,,Copilot,",
        )
    )
    assert lido.linhas[0]["descricao"] is None
    assert not lido.rejeitadas


def test_bloco_do_base360_que_nao_e_lista_e_recusado():
    conteudo = (
        b'<!DOCTYPE html><script id="mainData" type="application/json">{}</script>'
        b'<script id="cutData" type="application/json">[{"Agent_ID_Canonico": "a1"}]</script>'
    )
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "bloco_json_ausente"


def test_data_no_extremo_do_calendario_nao_quebra_a_janela():
    janela = conv.janela_das_atividades(["01/01/0001 00:00:00", "24/11/2026 14:56:16"])
    assert janela.contem(datetime(2026, 11, 5))
    assert conv.janela_das_atividades(["01/01/0001 00:00:00"]).inicio is None


# -- IA-P18: sem teto de célula além do teto do arquivo; aspas sem fechar dizem linha e coluna --

_INVENTARIO = (
    "Title ID,Name,Status,Date created,Last Modified,Publisher Type,Bot Id,Platform,Creator UPN,"
    "Instructions"
)


def test_celula_acima_do_teto_do_modulo_csv_e_aceita_sem_mexer_no_teto_global():
    import csv

    teto = csv.field_size_limit()
    longa = "x" * (teto + 70_000)
    lido = ler(_csv(_INVENTARIO, f'T_1,Agente,Available,,,Shared,,Copilot,,"{longa}"'))
    assert not lido.rejeitadas
    assert len(lido.linhas[0]["instrucoes"]) == len(longa)
    assert csv.field_size_limit() == teto


def test_aspas_sem_fechar_recusam_o_arquivo_com_linha_e_coluna():
    conteudo = _csv(
        _INVENTARIO,
        "T_1,Agente,Available,,,Shared,,Copilot,,curta",
        'T_2,Outro,Available,,,Shared,,Copilot,,"sem fechar',
        "T_3,Mais um,Available,,,Shared,,Copilot,,curta",
    )
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "arquivo_ilegivel"
    assert "linha 3" in str(recusa.value) and "coluna Instructions" in str(recusa.value)


def test_campo_com_aspas_quebra_de_linha_e_texto_depois_da_aspa_como_o_modulo_csv():
    import csv
    import io

    texto = 'a,b\r\n"um ""dois""\r\ntres"x,z\rc,"d"\n\n,\n'
    esperado = [v for v in csv.reader(io.StringIO(texto, newline="")) if any(v)]
    assert [v for v in leitura._registros(texto) if any(v)] == esperado


def test_aspa_escapada_no_fim_nao_fecha_o_campo():
    """`"abc""` no fim do arquivo é um campo aberto, não `abc"` fechado (revisão cruzada)."""
    conteudo = _csv(_INVENTARIO, 'T_1,Agente,Available,,,Shared,,Copilot,,"abc""')
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(conteudo)
    assert recusa.value.motivo == "arquivo_ilegivel" and "linha 2" in str(recusa.value)


def test_aspas_sem_fechar_no_cabecalho_dizem_a_linha_1():
    with pytest.raises(ArquivoRecusado) as recusa:
        ler(_csv('Title ID,"Bot Id,Publisher Type'))
    assert recusa.value.motivo == "arquivo_ilegivel" and "linha 1" in str(recusa.value)


def test_html_com_a_abertura_repetida_sem_fechar_e_lido_em_tempo_linear():
    import time

    abertura = b'<script id="mainData" type="application/json">'
    conteudo = b"<!DOCTYPE html>" + abertura * 200_000
    inicio = time.perf_counter()
    with pytest.raises(ArquivoRecusado):
        ler(conteudo)
    assert time.perf_counter() - inicio < 2
