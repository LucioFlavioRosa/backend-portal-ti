"""Duas escritas no Mapa de funções ao mesmo tempo, com conexões de verdade (CA-413).

Cadastrar, mudar de divisão e reordenar usam a mesma fila. Sem a trava comum, o cadastro
calculava a posição do fim enquanto a reordenação renumerava, e duas caixas ficavam com a
mesma posição; e duas reordenações liam a fila velha e uma se perdia.
"""

import threading

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.casos_de_uso import manter_mapa_de_funcoes as caso
from app.esquemas.mapa_de_funcoes import DivisaoNova, SubdivisaoNova
from app.esquemas.organizacao import Movimento
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _engine, _esperou_por_lock


@pytest.fixture
def fila():
    """Uma divisão comitada com A e B: a fixture de sempre faz rollback e a outra não veria."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        divisao = caso.cadastrar_divisao(s, DivisaoNova(nome=f"Fila {apoio.sufixo()}"))
        ids = [
            caso.cadastrar_subdivisao(
                s, SubdivisaoNova(divisao_id=divisao.id, nome=f"Caixa {apoio.sufixo()}")
            ).id
            for _ in range(2)
        ]
        s.commit()
    yield divisao.id, ids
    with _engine.begin() as c:
        c.execute(text("delete from funcao where bloco_id = :d"), {"d": divisao.id})
        c.execute(text("delete from bloco_de_capability where id = :d"), {"d": divisao.id})


def _subdivisoes(divisao_id: str) -> list[tuple[str, int, int]]:
    with _engine.connect() as c:
        return [
            tuple(linha)
            for linha in c.execute(
                text("select id, ordem, versao from funcao where bloco_id = :d order by ordem, id"),
                {"d": divisao_id},
            )
        ]


def _em_paralelo(primeira, segunda) -> dict[str, object]:
    """Roda `primeira` sem comitar, `segunda` numa thread, e prova que a segunda esperou."""
    desfecho: dict[str, object] = {}
    s1 = Session(bind=_engine)
    primeira(s1)

    def rodar() -> None:
        with Session(bind=_engine) as s2:
            try:
                desfecho["resultado"] = segunda(s2)
                s2.commit()
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = erro

    t = threading.Thread(target=rodar)
    t.start()
    try:
        assert _esperou_por_lock(prazo_segundos=3), "a segunda escrita não esperou a primeira"
    finally:
        s1.commit()
        s1.close()
        t.join(timeout=10)
    return desfecho


def test_cadastrar_durante_a_reordenacao_vai_para_o_fim_sem_empatar(fila):
    divisao_id, (a, _b) = fila
    desfecho = _em_paralelo(
        lambda s: caso.mover(s, "subdivisoes", a, Movimento(direcao="seguinte")),
        lambda s: caso.cadastrar_subdivisao(
            s, SubdivisaoNova(divisao_id=divisao_id, nome=f"Nova {apoio.sufixo()}")
        ),
    )
    assert not isinstance(desfecho["resultado"], Exception), desfecho
    ordens = [o for _, o, _ in _subdivisoes(divisao_id)]
    assert ordens == [1, 2, 3]
    assert _subdivisoes(divisao_id)[-1][0] == desfecho["resultado"].id


def test_duas_reordenacoes_ao_mesmo_tempo_nao_perdem_movimento_nem_versao(fila):
    divisao_id, (a, b) = fila
    with Session(bind=_engine) as s:
        c = caso.cadastrar_subdivisao(
            s, SubdivisaoNova(divisao_id=divisao_id, nome=f"Caixa {apoio.sufixo()}")
        ).id
        s.commit()
    versao_de_a = next(v for i, _, v in _subdivisoes(divisao_id) if i == a)
    seguinte = Movimento(direcao="seguinte")
    desfecho = _em_paralelo(
        lambda s: caso.mover(s, "subdivisoes", a, seguinte),
        lambda s: caso.mover(s, "subdivisoes", a, seguinte),
    )
    assert not isinstance(desfecho["resultado"], Exception), desfecho
    depois = _subdivisoes(divisao_id)
    assert [i for i, _, _ in depois] == [b, c, a]
    assert next(v for i, _, v in depois if i == a) == versao_de_a + 2
