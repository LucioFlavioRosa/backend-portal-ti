"""O que as migrations semeiam bate com `docs/handoff/referencias`: o teste é a conferência."""

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from tests.test_e2e_postgres import URL

REFERENCIAS = Path(__file__).resolve().parents[1] / "docs/handoff/referencias"
VOCABULARIOS = json.loads((REFERENCIAS / "vocabularios.json").read_text("utf-8"))

#: Textos que a migration 0020 (revisão de textos) troca em relação ao protótipo.
CRIT_DESC_REVISADA = {"Média": "Contorno possível por até 1 dia útil"}
TEMPO_REVISADO = {"basica": "só Camada 1"}
HOSPEDAGEM_SEM_SUBTITULO = {"saas", "confirmar"}
PERGUNTAS = json.loads((REFERENCIAS / "perguntas.json").read_text("utf-8"))["perguntas"]
MAPA = json.loads((REFERENCIAS / "mapa-de-capabilities.json").read_text("utf-8"))

_engine = create_engine(URL, pool_pre_ping=True)


def linhas(sql: str) -> list:
    with _engine.connect() as conexao:
        return list(conexao.execute(text(sql)))


def por_codigo(tabela: str, coluna: str = "rotulo") -> dict:
    return {
        linha.codigo: getattr(linha, coluna)
        for linha in linhas(f"select * from {tabela} order by ordem")  # noqa: S608
    }


def ordem_dos_codigos(tabela: str) -> list[str]:
    return [linha.codigo for linha in linhas(f"select codigo from {tabela} order by ordem")]  # noqa: S608


# -- dicionários --------------------------------------------------------------


def test_naturezas():
    nat = VOCABULARIOS["NAT"]
    assert ordem_dos_codigos("natureza") == list(nat)
    assert por_codigo("natureza") == {c: v["l"] for c, v in nat.items()}
    assert por_codigo("natureza", "rotulo_curto") == {c: v["c"] for c, v in nat.items()}
    assert por_codigo("natureza", "descricao") == {c: v["d"] for c, v in nat.items()}


def test_modelos_de_gestao():
    gestao = VOCABULARIOS["GESTAO"]
    assert ordem_dos_codigos("modelo_gestao") == ["ti", "compartilhada", "fornecedor", "isolada"]
    assert por_codigo("modelo_gestao") == {c: v["l"] for c, v in gestao.items()}
    assert por_codigo("modelo_gestao", "rotulo_curto") == {c: v["c"] for c, v in gestao.items()}
    assert por_codigo("modelo_gestao", "fora_da_ti") == {
        "ti": False, "compartilhada": False, "fornecedor": True, "isolada": True,
    }


def test_camadas_de_arquitetura():
    assert [
        (linha.codigo, linha.rotulo, linha.subtitulo)
        for linha in linhas("select * from camada_arquitetura order by ordem")
    ] == [(c["id"], c["nome"], c["sub"]) for c in VOCABULARIOS["LAYERS"]]


def test_hospedagens():
    assert [
        (linha.codigo, linha.rotulo, linha.subtitulo)
        for linha in linhas("select * from hospedagem order by ordem")
    ] == [
        (c["id"], c["nome"], None if c["id"] in HOSPEDAGEM_SEM_SUBTITULO else c["sub"])
        for c in VOCABULARIOS["HOSTS"]
    ]
    pendencias = [
        linha.codigo for linha in linhas("select codigo from hospedagem where e_pendencia")
    ]
    assert pendencias == ["confirmar"]


def test_situacoes():
    assert por_codigo("situacao_ativo") == VOCABULARIOS["STATUS_LABEL"]
    assert por_codigo("situacao_ativo", "conta_na_base") == {
        "implementacao": True, "em-uso": True, "substituicao": True,
        "desativado": False, "confirmar": False,
    }


def test_criticidades():
    assert ordem_dos_codigos("criticidade") == VOCABULARIOS["CRIT_ORDER"]
    assert por_codigo("criticidade", "faixa") == VOCABULARIOS["CRIT_BUCKET"]
    assert por_codigo("criticidade", "descricao") == {
        c: CRIT_DESC_REVISADA.get(c, VOCABULARIOS["CRIT_DESC"][c])
        for c in VOCABULARIOS["CRIT_ORDER"]
    }


def test_tolerancias_com_as_horas_do_prototipo():
    assert ordem_dos_codigos("tolerancia_parada") == VOCABULARIOS["TOL_OPTS"]
    assert por_codigo("tolerancia_parada", "horas") == {
        "Imediato": 0, "Até 1 h": 1, "Até 4 h úteis": 4, "1 dia útil": 24,
        "2 dias úteis": 48, "1 semana": 168, "1 mês": 720,
    }


def test_profundidades():
    assert por_codigo("profundidade") == VOCABULARIOS["PROF_LABEL"]
    assert por_codigo("profundidade", "nivel") == {"basica": 0, "intermediaria": 1, "profunda": 2}
    assert por_codigo("profundidade", "meses_do_selo") == VOCABULARIOS["RECERT_MESES"]
    assert por_codigo("profundidade", "tempo_estimado") == {
        c: TEMPO_REVISADO.get(c, v["tempo"]) for c, v in VOCABULARIOS["PROF_INFO"].items()
    }
    assert por_codigo("profundidade", "descricao") == {
        c: f"Recertificação: {m} meses (responsável técnico)"
        for c, m in VOCABULARIOS["RECERT_MESES"].items()
    }


def test_tipos_de_tecnologia_e_radar():
    assert por_codigo("tipo_tecnologia") == VOCABULARIOS["COMP_TIPOS"]
    radar = VOCABULARIOS["RADAR"]
    assert por_codigo("radar") == {c: v["l"] for c, v in radar.items()}
    assert por_codigo("radar", "descricao") == {c: v["d"] for c, v in radar.items()}
    assert por_codigo("radar", "gravidade") == {c: v["r"] for c, v in radar.items()}


def test_termos_de_tecnologia():
    consulta = "select rotulo from termo_de_tecnologia order by ordem"
    termos = [linha.rotulo for linha in linhas(consulta)]
    assert termos == VOCABULARIOS["TEC_GENERICAS"]
    assert len(termos) == 24


def test_palavras_de_ativo():
    palavras = {linha.rotulo for linha in linhas("select rotulo from palavra_de_ativo")}
    assert palavras == {
        "robô", "robo", "bot", "chatbot", "portal", "app", "aplicativo", "sistema", "painel",
        "dashboard", "fluxo", "automação", "integração", "serviço", "api", "site", "módulo",
        "relatório",
    }


def test_glossario():
    esperado = [
        (grupo, termo, definicao)
        for grupo, termos in VOCABULARIOS["GLOSSARIO"]
        for termo, definicao in termos
    ]
    assert [
        (linha.grupo, linha.termo, linha.definicao)
        for linha in linhas("select * from termo_do_glossario order by ordem")
    ] == esperado


def test_glossario_fala_a_lingua_de_quem_usa():
    """Ajustes pós-teste, D5: sem os códigos dos questionários nem etiquetas entre colchetes."""
    for linha in linhas("select termo, definicao from termo_do_glossario"):
        texto = f"{linha.termo} {linha.definicao}"
        assert not re.search(r"\bQ\d\b|\[[^\]]+\]", texto), texto


def test_camadas_da_ficha_batem_com_a_referencia():
    referencia = json.loads((REFERENCIAS / "perguntas.json").read_text("utf-8"))["camadas_2_a_5"]
    assert [
        (linha.numero, linha.secao, linha.titulo, linha.quem_responde, linha.por_que)
        for linha in linhas("select * from camada_da_ficha order by numero")
    ] == [(c["n"], c["id"], c["titulo"], c["who"], c["por"]) for c in referencia]


# -- capabilities (H5) --------------------------------------------------------


def test_mapa_tem_8_blocos_24_grupos_e_103_funcoes():
    assert linhas("select count(*) from bloco_de_capability")[0][0] == 8
    assert linhas("select count(*) from funcao")[0][0] == 103
    grupos = linhas("select count(*) from (select distinct bloco_id, grupo from funcao) g")
    assert grupos[0][0] == 24


def test_mapa_bate_com_a_referencia():
    assert [
        (linha.id, linha.nome, linha.area)
        for linha in linhas("select * from bloco_de_capability order by ordem")
    ] == [(b["id"], b["nome"], b["area"]) for b in MAPA]
    assert [
        (linha.id, linha.bloco_id, linha.grupo, linha.nome)
        for linha in linhas(
            "select f.* from funcao f join bloco_de_capability b on b.id = f.bloco_id "
            "order by b.ordem, f.ordem"
        )
    ] == [
        (f["id"], b["id"], g["nome"] or None, f["nome"])
        for b in MAPA
        for g in b["groups"]
        for f in g["funcs"]
    ]


# -- perguntas (J9) -----------------------------------------------------------


def test_sao_52_perguntas_sem_as_que_o_v54_removeu():
    """48 do v54, mais o9, o10, a6 e a7 da análise dos campos (17/11/2026)."""
    ids = {linha.id for linha in linhas("select id from pergunta")}
    assert len(ids) == 52
    assert not ids & {"a1", "m1", "i3"}


@pytest.mark.parametrize("pergunta", PERGUNTAS, ids=lambda p: p["id"])
def test_cada_pergunta_bate_com_a_referencia(pergunta):
    with _engine.connect() as conexao:
        linha = conexao.execute(
            text("select * from pergunta where id = :id"), {"id": pergunta["id"]}
        ).one()
    for campo in (
        "camada", "secao", "texto", "nivel", "opcional_na_basica", "tipo_resposta",
        "tipo_dependencia", "opcoes", "dica", "exemplo", "so_para_naturezas", "ordem",
        "destino", "restrita_a", "aceita_evidencia", "rotulo_do_complemento",
    ):
        assert getattr(linha, campo) == pergunta[campo], campo


def test_dispensas_batem_com_a_referencia_e_os_dois_casos_de_automacao():
    esperado = {
        (p["id"], "natureza", c) for p in PERGUNTAS for c in p["nao_se_aplica_a_naturezas"] or []
    } | {
        (p["id"], "gestao", c) for p in PERGUNTAS for c in p["nao_se_aplica_a_gestoes"] or []
    } | {
        (p["id"], "quem", c) for p in PERGUNTAS for c in p["nao_se_aplica_a_quem"] or []
    } | {("i6", "natureza", "automacao"), ("s7", "natureza", "automacao")}
    assert {tuple(linha) for linha in linhas(
        "select pergunta_id, por, codigo from pergunta_dispensa"
    )} == esperado


def test_toda_dispensa_tem_motivo_e_o_modulo_nao_tem_dispensa():
    motivos = {
        (linha.pergunta_id, linha.codigo): linha.motivo
        for linha in linhas("select * from pergunta_dispensa")
    }
    assert all(motivos.values())
    # 0035: o módulo responde tudo, e o vazio vale o do sistema principal.
    assert not [chave for chave in motivos if chave[1] == "modulo"]
    assert "quem percebe a falha" in motivos[("i6", "automacao")]
    assert "com qual usuário o robô entra" in motivos[("s7", "automacao")]


def test_variantes_batem_com_a_referencia():
    esperado: dict[tuple, dict] = {}
    for p in PERGUNTAS:
        for por, campo_chave, fonte in (
            ("gestao", "texto", p["texto_por_gestao"]),
            ("gestao", "dica", p["dica_por_gestao"]),
            ("natureza", "texto", p["texto_por_natureza"]),
            ("natureza", "dica", p["dica_por_natureza"]),
        ):
            for codigo, valor in (fonte or {}).items():
                esperado.setdefault((p["id"], por, codigo), {"texto": None, "dica": None})[
                    campo_chave
                ] = valor
    assert {
        (linha.pergunta_id, linha.por, linha.codigo): {"texto": linha.texto, "dica": linha.dica}
        for linha in linhas("select * from pergunta_variante")
    } == esperado
