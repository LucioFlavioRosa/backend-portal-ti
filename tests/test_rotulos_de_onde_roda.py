"""Os rótulos de onde roda e "Sem resposta" iguais ao HTML (FN-2, migration 0054, D18 e D19).

Roda a 0054 sobre os rótulos de antes, duas vezes: a segunda não muda nada, e nenhuma linha
de `ativo` ou `ativo_hospedagem` muda.
"""

from pathlib import Path

from sqlalchemy import text

from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import _ativo, conexao  # noqa: F401

_MIGRATION_0054 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0054_rotulos_de_onde_roda_e_sem_resposta.sql"
).read_text("utf-8")

#: O rótulo de cada código depois da 0054; os códigos ficam.
_HOSPEDAGEM = {
    "saas": "SaaS do fornecedor",
    "azure": "Assinatura Azure da Aegea",
    "onprem": "Data center próprio",
    "ot": "Unidades operacionais",
    "confirmar": "Sem resposta",
}


def _rotulos(c, tabela: str) -> dict[str, str]:
    return dict(c.execute(text(f"select codigo, rotulo from {tabela}")).all())  # noqa: S608


def test_ca333_o_dicionario_traz_os_rotulos_do_html(cliente, sessao):  # noqa: F811
    apoio.entra_com_papel(cliente, sessao)
    d = cliente.get("/api/dicionarios").json()
    assert {h["codigo"]: h["rotulo"] for h in d["hospedagens"]} == _HOSPEDAGEM
    situacoes = {s["codigo"]: s["rotulo"] for s in d["situacoes"]}
    assert situacoes.get("confirmar", "Sem resposta") == "Sem resposta"
    assert "A confirmar" not in situacoes.values()


def test_ca333_a_0054_troca_so_os_rotulos_e_e_idempotente(conexao):  # noqa: F811
    conexao.execute(
        text(
            "update hospedagem set rotulo = case codigo when 'azure' then 'Nuvem Aegea (Azure)' "
            "when 'onprem' then 'On-prem' when 'confirmar' then 'A confirmar' else rotulo end"
        )
    )
    conexao.execute(
        text("update situacao_ativo set rotulo = 'A confirmar' where codigo = 'confirmar'")
    )
    a = _ativo(conexao)
    conexao.execute(
        text("insert into ativo_hospedagem (ativo_id, hospedagem) values (:a, 'confirmar')"),
        {"a": a},
    )
    ativos = conexao.execute(text("select * from ativo order by id")).all()
    hospedagens = conexao.execute(text("select * from ativo_hospedagem order by 1, 2")).all()

    for _ in range(2):
        conexao.exec_driver_sql(_MIGRATION_0054)

    assert _rotulos(conexao, "hospedagem") == _HOSPEDAGEM
    assert _rotulos(conexao, "situacao_ativo")["confirmar"] == "Sem resposta"
    assert conexao.execute(text("select * from ativo order by id")).all() == ativos
    assert conexao.execute(text("select * from ativo_hospedagem order by 1, 2")).all() == (
        hospedagens
    )
