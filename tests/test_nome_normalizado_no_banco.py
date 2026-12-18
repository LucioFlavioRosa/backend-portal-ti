"""O nome normalizado do banco é o do Python (CA-430, CA-431) e a 0060 o recalcula (CA-432).

`mapa_nome_normalizado` repete em SQL a regra de `dominio/nome_do_ativo.nome_normalizado`: a
tela "Ligações sem cadastro", o aviso do registro e o Mapa de funções comparam os dois.
"""

# ruff: noqa: F811

import re
import sys
import unicodedata
from pathlib import Path

import psycopg2
import pytest
from sqlalchemy import event, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateIndex

from app.banco.tabelas_ativos import Dependencia
from app.casos_de_uso.listar_fora_do_inventario import citados_com_o_nome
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
    "  SÃO  PAULO\tÁgua\u00a0Tratada ",
    "Gestão de Ações — Ônibus",
    "Café \u2615\ufe0f",
    "Painel 📊\ufe0f da Operação",
    "n\u0303o\u200b quebra",
    "e\u0301\u0302\u0323 marcas empilhadas",
    "ÇÉÍÓÚÀÈÌÒÙÂÊÎÔÛÄËÏÖÜ",
    "\u3000espaço\u2003largo\u205f",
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
    assert _no_banco(conexao, ["Café \u2615\ufe0f"]) == ["cafe \u2615"]


def test_ca431_o_que_nao_e_marca_sem_espaco_fica_como_no_python(conexao):
    """As faixas antigas tiravam também marcas que envolvem (`Me`, como U+20DD): elas ficam."""
    antigas = [(0x0300, 0x036F), (0x1AB0, 0x1AFF), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF),
               (0xFE20, 0xFE2F)]
    fora = [
        chr(c)
        for a, b in antigas
        for c in range(a, b + 1)
        if unicodedata.category(chr(c)) not in ("Mn", "Cn")
    ]
    assert "\u20dd" in fora
    assert _divergencias(conexao, [f"a{m}b" for m in fora]) == []


# -- CA-432: a 0060 recalcula o Mapa de funções, ou para se dois nomes ficarem iguais --------

_0058 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0058_mapa_de_funcoes_editavel.sql"
).read_text("utf-8")
#: A regra da 0058: tirava só cinco faixas, e o seletor de variação ficava.
_FUNCAO_DA_0058 = _0058[
    _0058.index("create or replace function mapa_nome_normalizado") : _0058.index(
        "$f$;", _0058.index("create or replace function mapa_nome_normalizado")
    )
    + len("$f$;")
]
_EMOJI = "\u2615\ufe0f"


@pytest.fixture
def antes_da_0060(conexao):
    """Restaura a regra anterior do nome normalizado (função da 0058, gatilho, recálculo).

    Só a função volta; os índices da 0060 ficam. O gatilho da 0058 grava o nome com ela.
    """
    conexao.exec_driver_sql(_FUNCAO_DA_0058)
    assert _no_banco(conexao, [f"x{_EMOJI}"]) == [f"x{_EMOJI}"]
    return conexao


def _divisao(c, id: str, nome: str) -> None:
    c.execute(
        text("insert into bloco_de_capability (id, nome, ordem) values (:i, :n, 99)"),
        {"i": id, "n": nome},
    )


def _subdivisao(c, id: str, divisao: str, nome: str) -> None:
    c.execute(
        text("insert into funcao (id, bloco_id, nome, ordem) values (:i, :b, :n, 99)"),
        {"i": id, "b": divisao, "n": nome},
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


def _aplicar_0060(c) -> None:
    """Pelo cursor, sem parâmetros, como o `migrar.py`: o `%` do `format` é literal."""
    with c.connection.dbapi_connection.cursor() as cursor:
        cursor.execute(_0060)


def _aplicar_e_recusar(c) -> str:
    with pytest.raises(psycopg2.Error) as recusa, c.begin_nested():
        _aplicar_0060(c)
    return recusa.value.pgerror


def test_ca432_a_0060_recalcula_o_nome_e_rodar_de_novo_nao_muda_nada(antes_da_0060):
    c, s = antes_da_0060, apoio.sufixo()
    _divisao(c, f"B{s}", f"Café {s} {_EMOJI}")
    _divisao(c, f"C{s}", f"Outra {s}")
    _subdivisao(c, f"P{s}", f"B{s}", f"Painel {s} {_EMOJI}")
    # Mesmo nome em outra divisão não é colisão: o banco só exige o nome único na divisão.
    _subdivisao(c, f"Q{s}", f"C{s}", f"Painel {s} \u2615")
    assert _normalizados(c, s)[f"B{s}"] == f"cafe {s} {_EMOJI}"

    _aplicar_0060(c)
    depois = _normalizados(c, s)
    _aplicar_0060(c)

    assert depois == {
        f"B{s}": f"cafe {s} \u2615",
        f"C{s}": f"outra {s}",
        f"P{s}": f"painel {s} \u2615",
        f"Q{s}": f"painel {s} \u2615",
    }
    nomes = _normalizados(c, s, "nome")
    assert depois == {i: nome_normalizado(n) for i, n in nomes.items()}
    assert _normalizados(c, s) == depois


def test_ca432_o_nome_novo_de_uma_divisao_pode_ser_o_antigo_de_outra(antes_da_0060):
    """A 0058 tirava U+20DD, que não é `Mn`: as duas trocam de nome normalizado sem colidir."""
    c, s = antes_da_0060, apoio.sufixo()
    _divisao(c, f"B{s}", f"Painel {s}\ufe0f")
    _divisao(c, f"C{s}", f"Painel {s}\u20dd")
    assert _normalizados(c, s) == {f"B{s}": f"painel {s}\ufe0f", f"C{s}": f"painel {s}"}

    _aplicar_0060(c)

    assert _normalizados(c, s) == {f"B{s}": f"painel {s}", f"C{s}": f"painel {s}\u20dd"}


def test_ca432_a_chave_provisoria_do_recalculo_nao_e_nome_de_ninguem(antes_da_0060):
    """Um nome com caractere de controle e o id de outra divisão não atrapalha o recálculo."""
    c, s = antes_da_0060, apoio.sufixo()
    _divisao(c, f"b{s}", f"Café {s} {_EMOJI}")
    _divisao(c, f"C{s}", f"\x01b{s}")
    _divisao(c, f"D{s}", f" b{s}")

    _aplicar_0060(c)

    assert _normalizados(c, s) == {
        f"b{s}": f"cafe {s} \u2615",
        f"C{s}": f"\x01b{s}",
        f"D{s}": f"b{s}",
    }


def _grupo(mensagem: str, cabeca: str) -> set[str]:
    """Os nomes entre aspas do grupo de colisão que começa por `cabeca`, em qualquer ordem."""
    trecho = mensagem[mensagem.index(cabeca) + len(cabeca) :]
    trecho = re.split(r"; |\. Renomeie", trecho)[0]
    return set(re.findall(r'"([^"]*)"', trecho))


def test_ca432_divisoes_que_ficam_iguais_param_a_0060_sem_gravar(antes_da_0060):
    c, s = antes_da_0060, apoio.sufixo()
    _divisao(c, f"B{s}", f"Café {s} {_EMOJI}")
    _divisao(c, f"C{s}", f"Cafe {s} \u2615")
    _divisao(c, f"D{s}", f"CAFE {s} \u2615\u302a")
    antes = _normalizados(c, s)

    mensagem = _aplicar_e_recusar(c)

    assert _grupo(mensagem, "divisões ") == {
        f"Café {s} {_EMOJI}",
        f"Cafe {s} \u2615",
        f"CAFE {s} \u2615\u302a",
    }
    assert "até os nomes de cada grupo ficarem diferentes" in mensagem
    assert _normalizados(c, s) == antes
    assert _no_banco(c, [f"x{_EMOJI}"]) == [f"x{_EMOJI}"], "a função da 0058 ficou"


def test_ca432_duas_subdivisoes_da_mesma_divisao_que_ficam_iguais_param_a_0060(antes_da_0060):
    c, s = antes_da_0060, apoio.sufixo()
    _divisao(c, f"B{s}", f"Divisão {s}")
    _subdivisao(c, f"P{s}", f"B{s}", f"Painel {s} {_EMOJI}")
    _subdivisao(c, f"Q{s}", f"B{s}", f"Painel {s} \u2615")
    antes = _normalizados(c, s)

    mensagem = _aplicar_e_recusar(c)

    assert _grupo(mensagem, f'subdivisões da divisão "Divisão {s}": ') == {
        f"Painel {s} \u2615",
        f"Painel {s} {_EMOJI}",
    }
    assert _normalizados(c, s) == antes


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


def test_ca429_as_consultas_do_aviso_leem_pelos_indices_do_nome_citado(conexao):
    """O `or` do aviso (`_grupos_que_batem`) só deixa de ler a tabela toda com os dois índices.

    Explica as consultas que `citados_com_o_nome` de fato manda ao banco.
    """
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
            " union all select :a, :n, 'envia', 'dados', 'pessoa', :a"
        ),
        {"a": ativo, "n": f"Faturamento {s}"},
    )
    conexao.execute(text("analyze dependencia"))
    # Numa tabela de teste o Postgres prefere ler tudo; o que se prova é que ele PODE usar os dois.
    conexao.execute(text("set local enable_seqscan = off"))
    consultas: list[tuple[str, dict]] = []

    def guardar(_conexao, _cursor, sql, parametros, _contexto, _varios) -> None:
        if "FROM dependencia" in sql:
            consultas.append((sql, parametros))

    event.listen(conexao, "before_cursor_execute", guardar)
    try:
        citados = citados_com_o_nome(Session(bind=conexao), f"Faturamento {s}", 5)
    finally:
        event.remove(conexao, "before_cursor_execute", guardar)
    planos = [
        _nos(conexao.exec_driver_sql(f"explain (format json, costs off) {sql}", p).scalar())
        for sql, p in consultas
    ]

    assert [c.nome for c in citados] == [f"Faturamento {s}"]
    assert len(planos) == 2
    parecido_ou_igual, do_grupo = planos
    assert any(n["Node Type"] == "BitmapOr" for n in parecido_ou_igual)
    # Busca pelo índice (`Index Cond`), não varredura dele inteiro com filtro; bitmap ou não.
    assert _buscados(parecido_ou_igual) == set(_INDICES_DOS_CITADOS)
    assert _buscados(do_grupo) == {"dependencia_destino_externo_normalizado"}


def _nos(plano) -> list[dict]:
    """Todos os nós de um `explain (format json)`, do topo às folhas."""
    pendentes, nos = [plano[0]["Plan"]], []
    while pendentes:
        no = pendentes.pop()
        nos.append(no)
        pendentes.extend(no.get("Plans", []))
    return nos


def _buscados(nos: list[dict]) -> set[str]:
    """Os índices em que o plano busca por condição (`Index Cond`), em qualquer tipo de leitura."""
    return {n["Index Name"] for n in nos if "Index Name" in n and n.get("Index Cond")}
