"""O nome normalizado do banco é o do Python (CA-430, CA-431) e a 0060 o recalcula (CA-432).

`mapa_nome_normalizado` repete em SQL a regra de `dominio/nome_do_ativo.nome_normalizado`: a
tela "Ligações sem cadastro", o aviso do registro e o Mapa de funções comparam os dois.
"""

# ruff: noqa: F811

import sys
import unicodedata
from pathlib import Path

import psycopg2
import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.banco.tabelas_ativos import Dependencia
from app.dominio.nome_do_ativo import nome_normalizado
from tests import apoio_de_ativos as apoio
from tests.test_conversoes_do_refinamento import conexao  # noqa: F401

_0060 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0060_nome_normalizado_igual_ao_do_python_e_indice_dos_citados.sql"
).read_text("utf-8")

#: As marcas sem espaço (`Mn`) que a 0060 tira são as do Unicode 15.1 (Python 3.13, o da imagem
#: de produção); o 3.12 (Unicode 15.0) tem as mesmas. Python mais novo traz marcas novas, e a
#: paridade falha de propósito: o banco precisa de outra migration antes de a imagem mudar.
_TODOS = range(sys.maxunicode + 1)
_MARCAS = [chr(c) for c in _TODOS if unicodedata.category(chr(c)) == "Mn"]
_ESPACOS = [chr(c) for c in _TODOS if chr(c).isspace()]

_NOMES = [
    "Sistema de Faturamento",
    "  SÃO  PAULO\tÁgua Tratada ",
    "Gestão de Ações — Ônibus",
    "Café ☕️",
    "Painel 📊️ da Operação",
    "ño​ quebra",
    "ẹ́̂ marcas empilhadas",
    "ÇÉÍÓÚÀÈÌÒÙÂÊÎÔÛÄËÏÖÜ",
    "　espaço largo ",
    "",
]


def _no_banco(c, textos: list[str]) -> list[str]:
    return list(
        c.scalars(
            text(
                "select mapa_nome_normalizado(t) from unnest(cast(:t as text[]))"
                " with ordinality as u(t, i) order by i"
            ),
            {"t": textos},
        )
    )


def _divergencias(c, textos: list[str]) -> list[tuple[str, str, str]]:
    return [
        (f"U+{ord(t[1]):04X}" if len(t) == 3 else t, banco, nome_normalizado(t))
        for t, banco in zip(textos, _no_banco(c, textos), strict=True)
        if banco != nome_normalizado(t)
    ]


def test_ca431_toda_marca_sem_espaco_sai_como_no_python(conexao):
    """CA-430/CA-431: U+FE0F (seletor de variação) e as outras marcas fora das 5 faixas antigas."""
    assert len(_MARCAS) > 1900
    assert _divergencias(conexao, [f"a{m}b" for m in _MARCAS]) == []


def test_ca431_todo_espaco_do_python_colapsa_no_banco(conexao):
    assert _divergencias(conexao, [f"a{e}b" for e in _ESPACOS]) == []
    assert _divergencias(conexao, [f"{e}a{e}{e}b{e}" for e in _ESPACOS]) == []


def test_ca430_a_funcao_segue_imutavel_e_so_o_papel_da_aplicacao_a_executa(conexao):
    """O índice de expressão exige `immutable`; a 0058 só deu execução ao `painel_app`."""
    assert conexao.execute(
        text(
            "select p.provolatile, pg_get_function_arguments(p.oid),"
            " has_function_privilege('painel_app', p.oid, 'execute'),"
            " has_function_privilege('public', p.oid, 'execute')"
            " from pg_proc p where p.proname = 'mapa_nome_normalizado'"
        )
    ).all() == [("i", "texto text", True, False)]


def test_ca431_nomes_com_acento_emoji_e_espaco_largo_batem(conexao):
    assert _divergencias(conexao, _NOMES) == []
    assert _no_banco(conexao, ["Café ☕️"]) == ["cafe ☕"]


# -- CA-432: a 0060 recalcula o Mapa de funções, ou para se dois nomes ficarem iguais --------

#: O que a 0058 gravava: o seletor de variação ficava no nome normalizado.
_EMOJI = "\u2615\ufe0f"


def _divisao(c, id: str, nome: str, normalizado: str) -> None:
    c.execute(
        text(
            "insert into bloco_de_capability (id, nome, nome_normalizado, ordem)"
            " values (:i, :n, :z, 99)"
        ),
        {"i": id, "n": nome, "z": normalizado},
    )


def _subdivisao(c, id: str, divisao: str, nome: str, normalizado: str) -> None:
    c.execute(
        text(
            "insert into funcao (id, bloco_id, nome, nome_normalizado, ordem)"
            " values (:i, :b, :n, :z, 99)"
        ),
        {"i": id, "b": divisao, "n": nome, "z": normalizado},
    )


def _normalizados(c, s: str, coluna: str = "nome_normalizado") -> dict[str, str]:
    """Do id de cada divisão e subdivisão do teste para a `coluna` dela (nome normalizado, nome)."""
    return dict(
        c.execute(
            text(
                f"select id, {coluna} from bloco_de_capability where id like :s"
                f" union all select id, {coluna} from funcao where id like :s"
            ),
            {"s": f"%{s}"},
        ).all()
    )


def test_ca432_a_0060_recalcula_o_nome_e_rodar_de_novo_nao_muda_nada(conexao):
    s = apoio.sufixo()
    _divisao(conexao, f"B{s}", f"Café {s} {_EMOJI}", f"cafe {s} {_EMOJI}")
    _divisao(conexao, f"C{s}", f"Outra {s}", f"outra {s}")
    _subdivisao(conexao, f"P{s}", f"B{s}", f"Painel {s} {_EMOJI}", f"painel {s} {_EMOJI}")
    # Mesmo nome em outra divisão não é colisão: o banco só exige o nome único na divisão.
    _subdivisao(conexao, f"Q{s}", f"C{s}", f"Painel {s} \u2615", f"painel {s} \u2615")

    _aplicar_0060(conexao)
    depois = _normalizados(conexao, s)
    _aplicar_0060(conexao)

    assert depois == {
        f"B{s}": f"cafe {s} \u2615",
        f"C{s}": f"outra {s}",
        f"P{s}": f"painel {s} \u2615",
        f"Q{s}": f"painel {s} \u2615",
    }
    nomes = _normalizados(conexao, s, "nome")
    assert depois == {i: nome_normalizado(n) for i, n in nomes.items()}
    assert _normalizados(conexao, s) == depois


def _aplicar_0060(c) -> None:
    """Pelo cursor, sem parâmetros, como o `migrar.py`: o `%` do `format` é literal."""
    with c.connection.dbapi_connection.cursor() as cursor:
        cursor.execute(_0060)


def _aplicar_e_recusar(c) -> str:
    with pytest.raises(psycopg2.Error) as recusa, c.begin_nested():
        _aplicar_0060(c)
    return recusa.value.pgerror


def test_ca432_duas_divisoes_que_ficam_iguais_param_a_0060_sem_gravar(conexao):
    s = apoio.sufixo()
    _divisao(conexao, f"B{s}", f"Café {s} {_EMOJI}", f"cafe {s} {_EMOJI}")
    _divisao(conexao, f"C{s}", f"Cafe {s} \u2615", f"cafe {s} \u2615")
    antes = _normalizados(conexao, s)

    mensagem = _aplicar_e_recusar(conexao)

    assert f'divisões "Cafe {s} \u2615", "Café {s} {_EMOJI}"' in mensagem
    assert "Renomeie um de cada grupo" in mensagem
    assert _normalizados(conexao, s) == antes


def test_ca432_duas_subdivisoes_da_mesma_divisao_que_ficam_iguais_param_a_0060(conexao):
    s = apoio.sufixo()
    _divisao(conexao, f"B{s}", f"Divisão {s}", f"divisao {s}")
    _subdivisao(conexao, f"P{s}", f"B{s}", f"Painel {s} {_EMOJI}", f"painel {s} {_EMOJI}")
    _subdivisao(conexao, f"Q{s}", f"B{s}", f"Painel {s} \u2615", f"painel {s} \u2615")
    antes = _normalizados(conexao, s)

    mensagem = _aplicar_e_recusar(conexao)

    assert (
        f'subdivisões da divisão "Divisão {s}": "Painel {s} \u2615", "Painel {s} {_EMOJI}"'
        in mensagem
    )
    assert _normalizados(conexao, s) == antes


# -- CA-429: a busca do citado usa índice -------------------------------------------------------

_INDICES_DOS_CITADOS = {
    "dependencia_destino_externo_trgm": "using gin (destino_externo gin_trgm_ops)",
    "dependencia_destino_externo_normalizado": "(mapa_nome_normalizado(destino_externo))",
}


def test_ca429_o_banco_e_o_orm_tem_os_indices_do_nome_citado(conexao):
    no_banco = dict(
        conexao.execute(
            text("select indexname, indexdef from pg_indexes where tablename = 'dependencia'")
        ).all()
    )
    do_orm = {
        i.name: str(CreateIndex(i).compile(dialect=postgresql.dialect()))
        for i in Dependencia.__table__.indexes
    }
    migration = " ".join(_0060.lower().split())

    for nome, trecho in _INDICES_DOS_CITADOS.items():
        assert trecho in no_banco[nome].lower()
        assert no_banco[nome].endswith("WHERE (destino_externo IS NOT NULL)")
        # O ORM escreve o mesmo `create index` da migration.
        orm = " ".join(do_orm[nome].lower().split())
        assert orm.replace("create index", "create index if not exists") + ";" in migration


def test_ca429_o_nome_igual_ou_parecido_do_aviso_le_pelos_dois_indices(conexao):
    """O `or` do aviso (`_grupos_que_batem`) só deixa de ler a tabela toda com os dois índices."""
    s = apoio.sufixo()
    ativo = conexao.scalar(
        text(
            "insert into ativo (codigo, nome, nome_normalizado, descricao, situacao, versao)"
            " values (:c, :n, :n, 'Ativo que cita muitos sistemas', 'em-uso', 1) returning id"
        ),
        {"c": f"T-{s}", "n": f"ativo {s}"},
    )
    conexao.execute(
        text(
            "insert into dependencia (origem_id, destino_externo, sentido_externo, tipo, fonte,"
            " declarada_no_ativo) select :a, 'Sistema ' || md5(g::text), 'envia', 'dados',"
            " 'pessoa', :a from generate_series(1, 5000) g"
        ),
        {"a": ativo},
    )
    conexao.execute(text("analyze dependencia"))
    # Numa tabela de teste o Postgres prefere ler tudo; o que se prova é que ele PODE usar os dois.
    conexao.execute(text("set local enable_seqscan = off"))
    plano = "\n".join(
        conexao.scalars(
            text(
                "explain (costs off) select distinct destino_externo from dependencia"
                " where destino_externo is not null and not a_confirmar"
                " and (destino_externo % :n or mapa_nome_normalizado(destino_externo) = :c)"
            ),
            {"n": "Faturamento", "c": "faturamento"},
        )
    )

    assert "BitmapOr" in plano
    assert all(nome in plano for nome in _INDICES_DOS_CITADOS)
