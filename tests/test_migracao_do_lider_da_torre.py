"""CA-284: a 0048 leva o texto antigo do líder para uma pessoa, e o relatório diz o que conferir."""

# ruff: noqa: F811

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.casos_de_uso.relatorio_de_lideres import relatorio
from tests import apoio_de_ativos as apoio
from tests.test_conversoes_do_refinamento import conexao  # noqa: F401

_0048 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0048_lider_da_torre_vira_pessoa.sql"
).read_text("utf-8")


def _torre(c, id: str, lider: str | None, *, bp: bool = False) -> None:
    c.execute(
        text(
            "insert into torre (id, nome, lider, business_partners) values (:i, :n, :l, :b)"
        ),
        {"i": id, "n": f"Torre {id}", "l": lider, "b": bp},
    )


def _pessoa(c, nome: str, email: str | None = None) -> str:
    return str(
        c.scalar(
            text("insert into pessoa (nome, email) values (:n, :e) returning id"),
            {"n": nome, "e": email},
        )
    )


def _lideres(c, torre_id: str) -> list[str]:
    return list(
        c.scalars(text("select nome from lider_da_torre where torre_id = :t"), {"t": torre_id})
    )


def _pessoas(c, sufixo: str) -> int:
    return c.scalar(text("select count(*) from pessoa where nome ilike :n"), {"n": f"%{sufixo}%"})


def test_ca284_a_0048_casa_cria_e_roda_de_novo_sem_mudar(conexao):
    s = apoio.sufixo()
    _pessoa(conexao, f"João da Silva {s}", f"joao.{s}@exemplo.invalid")
    _torre(conexao, f"casa-{s}", f"  joao   DA silva {s} ")
    _torre(conexao, f"cria-{s}", f"Fulana Nova {s}")
    _pessoa(conexao, f"Homônimo {s}")
    _pessoa(conexao, f"Homônimo {s}")
    _torre(conexao, f"ambigua-{s}", f"Homônimo {s}")
    _torre(conexao, f"feita-{s}", f"Texto {s}")
    conexao.execute(
        text("insert into lider_da_torre (torre_id, nome) values (:t, :n)"),
        {"t": f"feita-{s}", "n": f"Já Escolhido {s}"},
    )
    _torre(conexao, f"vazia-{s}", "  ")
    _torre(conexao, f"bps-{s}", f"Não É Torre {s}", bp=True)

    conexao.exec_driver_sql(_0048)
    pessoas_depois = _pessoas(conexao, s)
    conexao.exec_driver_sql(_0048)

    assert _lideres(conexao, f"casa-{s}") == [f"João da Silva {s}"]
    assert _lideres(conexao, f"cria-{s}") == [f"Fulana Nova {s}"]
    assert _lideres(conexao, f"ambigua-{s}") == [f"Homônimo {s}"]
    assert _lideres(conexao, f"feita-{s}") == [f"Já Escolhido {s}"]
    assert _lideres(conexao, f"vazia-{s}") == []
    assert _lideres(conexao, f"bps-{s}") == []
    # João já existia; Fulana e o terceiro Homônimo nasceram sem e-mail; a segunda vez não cria.
    assert pessoas_depois == _pessoas(conexao, s) == 5
    sem_email = conexao.scalar(
        text("select count(*) from pessoa where nome = :n and email is null"),
        {"n": f"Fulana Nova {s}"},
    )
    assert sem_email == 1
    texto = conexao.scalar(text("select lider from torre where id = :i"), {"i": f"casa-{s}"})
    assert texto == f"  joao   DA silva {s} "


def test_ca284_o_relatorio_lista_a_pessoa_criada_e_o_nome_ambiguo(conexao):
    s = apoio.sufixo()
    _pessoa(conexao, f"Certa {s}", f"certa.{s}@exemplo.invalid")
    _torre(conexao, f"certa-{s}", f"Certa {s}")
    _torre(conexao, f"cria-{s}", f"Fulana Nova {s}")
    _pessoa(conexao, f"Homônimo {s}")
    _torre(conexao, f"ambigua-{s}", f"Homonimo {s}")
    _pessoa(conexao, f"Homonimo {s}")
    conexao.exec_driver_sql(_0048)

    linhas = {x.torre_id: x for x in relatorio(Session(bind=conexao))}

    assert f"certa-{s}" not in linhas
    assert linhas[f"cria-{s}"].lider == f"Fulana Nova {s}"
    assert linhas[f"cria-{s}"].situacao == "pessoa sem e-mail: complete o e-mail no cadastro"
    assert linhas[f"ambigua-{s}"].situacao.startswith("3 pessoas com este nome")
