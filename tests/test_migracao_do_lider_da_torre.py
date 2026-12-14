"""CA-284: a 0051 liga cada líder da torre a uma pessoa, e o relatório diz o que conferir."""

# ruff: noqa: F811

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.casos_de_uso.relatorio_de_lideres import relatorio
from app.dominio.nome_do_ativo import nome_normalizado
from tests import apoio_de_ativos as apoio
from tests.test_conversoes_do_refinamento import conexao  # noqa: F401

_0051 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0051_lider_da_torre_vira_pessoa.sql"
).read_text("utf-8")


def _torre(c, id: str, lider: str | None, *, bp: bool = False) -> None:
    c.execute(
        text("insert into torre (id, nome, lider, business_partners) values (:i, :n, :l, :b)"),
        {"i": id, "n": f"Torre {id}", "l": lider, "b": bp},
    )


def _pessoa(c, nome: str, email: str | None = None) -> str:
    return str(
        c.scalar(
            text("insert into pessoa (nome, email) values (:n, :e) returning id"),
            {"n": nome, "e": email},
        )
    )


def _lider(c, torre_id: str) -> list[tuple[str, str | None]]:
    """Os líderes ligados da torre: (nome mostrado, pessoa_id)."""
    return [
        (nome, str(pessoa) if pessoa else None)
        for nome, pessoa in c.execute(
            text(
                "select coalesce(p.nome, l.nome), l.pessoa_id from lider_da_torre l "
                "left join pessoa p on p.id = l.pessoa_id where l.torre_id = :t and l.ativo"
            ),
            {"t": torre_id},
        )
    ]


def _pessoas(c, sufixo: str) -> int:
    return c.scalar(text("select count(*) from pessoa where nome ilike :n"), {"n": f"%{sufixo}%"})


def test_ca284_a_0051_liga_cria_uma_vez_e_roda_de_novo_sem_mudar(conexao):
    s = apoio.sufixo()
    joao = _pessoa(conexao, f"João da Silva {s}", f"joao.{s}@exemplo.invalid")
    _torre(conexao, f"acento-{s}", f"  joao\tDA\nsilva {s} ")
    _torre(conexao, f"uma-{s}", f"Fulana  Nova {s}")
    _torre(conexao, f"outra-{s}", f"fulana nova {s}")
    _torre(conexao, f"branco-{s}", " \t\n ")
    _torre(conexao, f"bps-{s}", f"Não É Torre {s}", bp=True)
    _torre(conexao, f"copiada-{s}", "texto que a 0044 já copiou")
    conexao.execute(
        text("insert into lider_da_torre (torre_id, nome) values (:t, :n)"),
        {"t": f"copiada-{s}", "n": f"Legado {s}"},
    )

    conexao.exec_driver_sql(_0051)
    pessoas_depois = _pessoas(conexao, s)
    conexao.exec_driver_sql(_0051)

    assert _lider(conexao, f"acento-{s}") == [(f"João da Silva {s}", joao)]
    [(nome, fulana)] = _lider(conexao, f"uma-{s}")
    assert nome == f"Fulana Nova {s}" and fulana
    assert _lider(conexao, f"outra-{s}") == [(f"Fulana Nova {s}", fulana)]
    [(legado, pessoa_legado)] = _lider(conexao, f"copiada-{s}")
    assert legado == f"Legado {s}" and pessoa_legado
    assert _lider(conexao, f"branco-{s}") == []
    assert _lider(conexao, f"bps-{s}") == []
    # João já existia; Fulana nasce uma vez para as duas torres, e Legado também.
    assert pessoas_depois == _pessoas(conexao, s) == 3
    email = text("select email from pessoa where id = :i")
    assert conexao.scalar(email, {"i": fulana}) is None
    texto = conexao.scalar(text("select lider from torre where id = :i"), {"i": f"acento-{s}"})
    assert texto == f"  joao\tDA\nsilva {s} "


def test_ca284_nome_ambiguo_fica_sem_pessoa_e_nao_cria_outra(conexao):
    s = apoio.sufixo()
    _pessoa(conexao, f"Homônimo {s}")
    _pessoa(conexao, f"Homonimo {s}")
    _torre(conexao, f"a-{s}", f"HOMONIMO {s}")
    _torre(conexao, f"b-{s}", f"homônimo {s}")

    conexao.exec_driver_sql(_0051)

    assert _lider(conexao, f"a-{s}") == [(f"HOMONIMO {s}", None)]
    assert _lider(conexao, f"b-{s}") == [(f"homônimo {s}", None)]
    assert _pessoas(conexao, s) == 2


def test_ca284_o_relatorio_lista_a_pessoa_sem_email_e_o_nome_ambiguo(conexao):
    s = apoio.sufixo()
    _pessoa(conexao, f"Certa {s}", f"certa.{s}@exemplo.invalid")
    _torre(conexao, f"certa-{s}", f"Certa {s}")
    _torre(conexao, f"cria-{s}", f"Fulana Nova {s}")
    _pessoa(conexao, f"Homônimo {s}")
    _pessoa(conexao, f"Homonimo {s}")
    _torre(conexao, f"ambigua-{s}", f"Homonimo {s}")
    conexao.exec_driver_sql(_0051)

    linhas = {x.torre_id: x for x in relatorio(Session(bind=conexao))}

    assert f"certa-{s}" not in linhas
    assert linhas[f"cria-{s}"].lider == f"Fulana Nova {s}"
    assert linhas[f"cria-{s}"].situacao == "pessoa sem e-mail: complete o e-mail no cadastro"
    assert linhas[f"ambigua-{s}"].situacao.startswith("2 pessoas com este nome")


def test_ca284_a_0051_normaliza_como_o_dominio(conexao):
    s = apoio.sufixo()
    combinante = _pessoa(conexao, f"Jose\u0301 Combinado {s}")  # o acento é marca à parte
    _torre(conexao, f"combinante-{s}", f"JOSÉ combinado {s}")
    _torre(conexao, f"nbsp-{s}", f"Ana\u00a0Sem\u00a0Quebra {s}")
    _torre(conexao, f"tab-{s}", f"Rui\tCom\tTab {s}")

    conexao.exec_driver_sql(_0051)

    assert _lider(conexao, f"combinante-{s}") == [(f"Jose\u0301 Combinado {s}", combinante)]
    for torre, nome in ((f"nbsp-{s}", f"Ana Sem Quebra {s}"), (f"tab-{s}", f"Rui Com Tab {s}")):
        [(mostrado, pessoa)] = _lider(conexao, torre)
        assert mostrado == nome and pessoa
    for nome in (f"Ana Sem Quebra {s}", f"Rui Com Tab {s}"):
        criada = conexao.scalar(text("select count(*) from pessoa where nome = :n"), {"n": nome})
        assert criada == 1
    # A mesma regra do domínio: o que a 0051 casou, `nome_normalizado` também casa.
    assert nome_normalizado(f"Ana\u00a0Sem\u00a0Quebra {s}") == f"ana sem quebra {s}"
    assert nome_normalizado(f"Jose\u0301 Combinado {s}") == nome_normalizado(f"JOSÉ combinado {s}")


def test_ca284_a_torre_com_dois_lideres_fica_com_os_dois(conexao):
    s = apoio.sufixo()
    joao = _pessoa(conexao, f"João Lima {s}")
    _torre(conexao, f"duas-{s}", None)
    for nome in (f"João Lima {s}", f"Joao Lima {s}", f"Outra Pessoa {s}"):
        conexao.execute(
            text("insert into lider_da_torre (torre_id, nome) values (:t, :n)"),
            {"t": f"duas-{s}", "n": nome},
        )

    conexao.exec_driver_sql(_0051)

    lideres = _lider(conexao, f"duas-{s}")
    assert len(lideres) == 3
    assert [p for _, p in lideres].count(joao) == 2  # as duas linhas da mesma pessoa
    linhas = [x for x in relatorio(Session(bind=conexao)) if x.torre_id == f"duas-{s}"]
    assert [x.situacao for x in linhas] == ["torre com 3 líderes: escolha um"]