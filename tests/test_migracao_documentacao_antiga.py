"""CA-275: a 0046 transforma o link antigo e os arquivos da i10 em versões da documentação."""

from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, ficha, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import _ativo, _resposta, conexao  # noqa: F401
from tests.test_conversoes_do_refinamento import _responder as _gravar

_MIGRATION_0046 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0046_versoes_da_documentacao_antiga.sql"
).read_text("utf-8")


def _complemento(c, ativo, complemento):
    c.execute(
        text("update resposta set complemento = :c where ativo_id = :a and pergunta_id = 'i10'"),
        {"a": ativo, "c": complemento},
    )


def _evidencia(c, ativo, quando, *, pergunta="i10", nome="manual.pdf") -> str:
    id = str(uuid4())
    c.execute(
        text(
            "insert into evidencia "
            "(id, ativo_id, pergunta_id, nome, caminho_blob, tamanho, tipo_mime, enviada_em) "
            "values (:id, :a, :p, :n, :caminho, 10, 'application/pdf', cast(:q as timestamptz))"
        ),
        {"id": id, "a": ativo, "p": pergunta, "n": nome, "caminho": f"teste/{id}", "q": quando},
    )
    return id


def _versoes(c, ativo):
    return c.execute(
        text(
            "select numero, tipo, url, evidencia_id::text as evidencia_id, enviada_em::date::text "
            "as dia from documentacao_versao where ativo_id = :a order by numero"
        ),
        {"a": ativo},
    ).all()


def test_ca275_link_e_arquivos_antigos_viram_versoes_em_ordem_de_data(conexao):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "i10", "Sim", quando="2026-11-01")
    _complemento(conexao, a, "https://wiki.exemplo/manual")
    outubro = _evidencia(conexao, a, "2026-10-01")
    dezembro = _evidencia(conexao, a, "2026-12-01")
    _evidencia(conexao, a, "2026-10-15", pergunta="i5")

    conexao.exec_driver_sql(_MIGRATION_0046)

    assert _versoes(conexao, a) == [
        (1, "arquivo", None, outubro, "2026-10-01"),
        (2, "link", "https://wiki.exemplo/manual", None, "2026-11-01"),
        (3, "arquivo", None, dezembro, "2026-12-01"),
    ]
    # Nada se apaga: o link continua no complemento da resposta.
    assert _resposta(conexao, a, "i10").complemento == "https://wiki.exemplo/manual"


def test_ca275_o_link_vale_mesmo_depois_do_nao(conexao):  # noqa: F811
    """As versões ficam guardadas com qualquer resposta; a tela mostra a atual só com Sim."""
    a = _ativo(conexao)
    _gravar(conexao, a, "i10", "Não", quando="2026-11-20")
    _complemento(conexao, a, "http://intranet/doc")
    conexao.exec_driver_sql(_MIGRATION_0046)
    assert _versoes(conexao, a) == [(1, "link", "http://intranet/doc", None, "2026-11-20")]


def test_ca275_complemento_que_nao_e_link_nao_vira_versao(conexao):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "i10", "Sim")
    _complemento(conexao, a, "no SharePoint da área")
    sem_nada = _ativo(conexao)
    conexao.exec_driver_sql(_MIGRATION_0046)
    assert _versoes(conexao, a) == []
    assert _versoes(conexao, sem_nada) == []


def test_ca275_data_empatada_poe_o_link_antes_e_os_arquivos_pelo_id(conexao):  # noqa: F811
    a = _ativo(conexao)
    _gravar(conexao, a, "i10", "Sim", quando="2026-11-01")
    _complemento(conexao, a, "https://wiki.exemplo/manual")
    arquivos = sorted(_evidencia(conexao, a, "2026-11-01") for _ in range(2))
    conexao.exec_driver_sql(_MIGRATION_0046)
    assert [(v.numero, v.tipo, v.evidencia_id) for v in _versoes(conexao, a)] == [
        (1, "link", None),
        (2, "arquivo", arquivos[0]),
        (3, "arquivo", arquivos[1]),
    ]


def test_ca275_a_ficha_mostra_a_mais_recente_como_atual(cliente, sessao, ficha):  # noqa: F811
    antiga = _evidencia(sessao, ficha["id"], "2026-10-01", nome="manual-antigo.pdf")
    nova = _evidencia(sessao, ficha["id"], "2026-12-01", nome="manual-novo.pdf")
    sessao.connection().exec_driver_sql(_MIGRATION_0046)
    apoio.entra_com_papel(cliente, sessao, "comum")
    ficha_lida = cliente.get(f"/api/ativos/{ficha['id']}").json()
    i10 = next(p for c in ficha_lida["camadas"] for p in c["perguntas"] if p["id"] == "i10")
    doc = i10["documentacao"]
    assert (doc["atual"]["numero"], doc["atual"]["evidencia_id"]) == (2, nova)
    assert doc["atual"]["nome"] == "manual-novo.pdf"
    assert [v["evidencia_id"] for v in doc["anteriores"]] == [antiga]


def test_ca275_rodar_de_novo_nao_duplica(conexao):  # noqa: F811
    a = _ativo(conexao)
    _evidencia(conexao, a, "2026-10-01")
    conexao.exec_driver_sql(_MIGRATION_0046)
    conexao.exec_driver_sql(_MIGRATION_0046)
    assert len(_versoes(conexao, a)) == 1
