"""As conversões de respostas da 0020 (README de refinamento de campos, PR 2).

Roda o trecho de conversões da migration sobre respostas no formato antigo, duas vezes: a
segunda não muda nada. Nada se apaga, e o valor anterior fica em `ativo_auditoria`.
"""

import json
import re
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
_MIGRATION = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0020_refinamento_das_perguntas.sql"
).read_text("utf-8")
CONVERSOES = re.search(
    r"-- conversoes: inicio\n(.*)-- conversoes: fim", _MIGRATION, re.DOTALL
).group(1)


@pytest.fixture
def conexao():
    c = _engine.connect()
    t = c.begin()
    yield c
    t.rollback()
    c.close()


def _ativo(c) -> str:
    id = str(uuid4())
    sufixo = uuid4().hex[:8]
    c.execute(
        text(
            "insert into ativo (id, codigo, nome, nome_normalizado, descricao, situacao, versao) "
            "values (:id, :codigo, :nome, :normalizado, 'Ativo do teste de conversão', 'em-uso', 1)"
        ),
        {
            "id": id,
            "codigo": f"T-{sufixo}",
            "nome": f"Ativo {sufixo}",
            "normalizado": f"ativo {sufixo}",
        },
    )
    return id


def _responder(
    c, ativo, pergunta, valor, *, nao_sei=False, quando="2026-11-01", origem="declarada"
):
    c.execute(
        text(
            "insert into resposta "
            "(ativo_id, pergunta_id, valor, nao_sei, origem, respondida_em, versao) "
            "values (:a, :p, cast(:v as jsonb), :n, :o, cast(:q as timestamptz), 1)"
        ),
        {"a": ativo, "p": pergunta, "v": json.dumps(valor), "n": nao_sei, "o": origem, "q": quando},
    )


def _resposta(c, ativo, pergunta):
    return c.execute(
        text(
            "select valor #>> '{}' as valor, complemento, nao_sei, origem, versao "
            "from resposta where ativo_id = :a and pergunta_id = :p"
        ),
        {"a": ativo, "p": pergunta},
    ).one_or_none()


def _converter(c):
    c.exec_driver_sql(CONVERSOES)


@pytest.mark.parametrize(
    ("pergunta", "antes", "depois", "complemento"),
    [
        ("o1", "Pessoa de Apoio", "Sim", None),
        ("o1", "ninguém", "Não", None),
        ("o1", " Ninguem ", "Não", None),
        ("o1", "não", "Não", None),
        ("d5", "Indicador de perdas", "Sim", "Indicador de perdas"),
        ("d5", "não", "Não", None),
        ("i10", "https://exemplo.invalid/doc", "Sim", "https://exemplo.invalid/doc"),
        ("i10", "não existe", "Não", None),
        ("i6", "Ferramenta de monitoração → plantão", "Sim", None),
        ("s7", "2 contas no cofre", "Sim", None),
        ("s9", "Não", "Não", None),
    ],
)
def test_texto_livre_vira_sim_ou_nao(conexao, pergunta, antes, depois, complemento):
    a = _ativo(conexao)
    _responder(conexao, a, pergunta, antes)
    _converter(conexao)
    r = _resposta(conexao, a, pergunta)
    assert (r.valor, r.complemento) == (depois, complemento)


def test_nao_sei_e_resposta_vazia_ficam_como_estao(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "o1", "Não sei", nao_sei=True)
    _responder(conexao, a, "d5", "")
    _converter(conexao)
    assert _resposta(conexao, a, "o1").valor == "Não sei"
    assert _resposta(conexao, a, "o1").nao_sei is True
    assert _resposta(conexao, a, "d5").valor == ""


@pytest.mark.parametrize(
    ("antes", "depois"),
    [
        ("Restauração testada nos últimos 12 meses", "Sim"),
        ("Existe, restauração nunca testada", "Não"),
        ("Não existe", "Não"),
        ("Responsabilidade do fornecedor (SaaS)", "Responsabilidade do fornecedor (SaaS)"),
    ],
)
def test_i5_antiga_vira_sim_ou_nao(conexao, antes, depois):
    a = _ativo(conexao)
    _responder(conexao, a, "i5", antes)
    _converter(conexao)
    assert _resposta(conexao, a, "i5").valor == depois


def test_i12_recente_vence_a_i5(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "i5", "Não existe")
    _responder(conexao, a, "i12", "2026-03", quando="2026-11-01")
    _converter(conexao)
    assert _resposta(conexao, a, "i5").valor == "Sim"


def test_i12_recente_preenche_a_i5_vazia(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "i12", "2025-12", quando="2026-11-15")
    _converter(conexao)
    r = _resposta(conexao, a, "i5")
    assert (r.valor, r.origem) == ("Sim", "declarada")


@pytest.mark.parametrize("mes", ["2025-11", "2024-06"])
def test_i12_antiga_nao_muda_a_i5(conexao, mes):
    """O teste de novembro de 2025, respondido em novembro de 2026, já tem mais de 12 meses."""
    a = _ativo(conexao)
    _responder(conexao, a, "i5", "Existe, restauração nunca testada")
    _responder(conexao, a, "i12", mes, quando="2026-11-15")
    _converter(conexao)
    assert _resposta(conexao, a, "i5").valor == "Não"


def test_i12_nao_troca_a_responsabilidade_do_fornecedor(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "i5", "Responsabilidade do fornecedor (SaaS)")
    _responder(conexao, a, "i12", "2026-10", quando="2026-11-01")
    _converter(conexao)
    assert _resposta(conexao, a, "i5").valor == "Responsabilidade do fornecedor (SaaS)"


@pytest.mark.parametrize(
    ("c2", "o2"),
    [
        ("Time interno da Aegea", "Equipe interna da Aegea"),
        ("Fábrica de software contratada", "Fábrica de software contratada"),
        ("Quem desenvolveu, sem contrato", None),
        ("Ninguém hoje", None),
    ],
)
def test_c2_vai_para_a_o2_vazia_so_quando_tem_par(conexao, c2, o2):
    a = _ativo(conexao)
    _responder(conexao, a, "c2", c2)
    _converter(conexao)
    r = _resposta(conexao, a, "o2")
    assert (r.valor if r else None) == o2
    assert _resposta(conexao, a, "c2").valor == c2, "a c2 retirada guarda a resposta"


def test_c2_nao_sobrescreve_a_o2_respondida(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "c2", "Time interno da Aegea")
    _responder(conexao, a, "o2", "Fornecedor do produto")
    _converter(conexao)
    assert _resposta(conexao, a, "o2").valor == "Fornecedor do produto"


def test_c2_preenche_a_o2_limpa(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "c2", "Time interno da Aegea")
    _responder(conexao, a, "o2", "")
    _converter(conexao)
    assert _resposta(conexao, a, "o2").valor == "Equipe interna da Aegea"


def test_o8_sem_a_opcao_antiga_guarda_a_resposta(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "o8", "Não se aplica (interno)")
    _converter(conexao)
    assert _resposta(conexao, a, "o8").valor == "Não se aplica (interno)"


def test_as_conversoes_sao_idempotentes_e_deixam_o_anterior_no_historico(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "o1", "Pessoa de Apoio")
    _responder(conexao, a, "d5", "Indicador de perdas")
    _responder(conexao, a, "i5", "Existe, restauração nunca testada")
    _responder(conexao, a, "i12", "2026-06", quando="2026-11-01")
    _responder(conexao, a, "c2", "Time interno da Aegea")
    _converter(conexao)
    primeira = {p: tuple(_resposta(conexao, a, p)) for p in ("o1", "d5", "i5", "i12", "c2", "o2")}
    _converter(conexao)
    segunda = {p: tuple(_resposta(conexao, a, p)) for p in ("o1", "d5", "i5", "i12", "c2", "o2")}
    assert primeira == segunda
    anteriores = set(
        conexao.execute(
            text(
                "select campo, valor_anterior from ativo_auditoria "
                "where ativo_id = :a and tabela = 'resposta' and campo like :campo"
            ),
            {"a": a, "campo": "%:valor"},
        )
    )
    assert ("o1:valor", "Pessoa de Apoio") in anteriores
    assert ("i5:valor", "Existe, restauração nunca testada") in anteriores


def test_mes_invalido_na_i12_nao_derruba_a_migration(conexao):
    """Revisão do Codex: o padrão aceitava 2026-13 e o `to_date` abortava a migration."""
    a = _ativo(conexao)
    _responder(conexao, a, "i5", "Não existe")
    _responder(conexao, a, "i12", "2026-13", quando="2026-11-01")
    _converter(conexao)
    assert _resposta(conexao, a, "i5").valor == "Não"


def test_i12_recente_nao_troca_o_nao_sei_da_i5(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "i5", "Não sei", nao_sei=True)
    _responder(conexao, a, "i12", "2026-06", quando="2026-11-01")
    _converter(conexao)
    r = _resposta(conexao, a, "i5")
    assert (r.valor, r.nao_sei) == ("Não sei", True)


def test_valor_que_nao_e_texto_fica_como_esta(conexao):
    a = _ativo(conexao)
    _responder(conexao, a, "s9", {"inesperado": True})
    _converter(conexao)
    assert _resposta(conexao, a, "s9").valor == '{"inesperado": true}'
