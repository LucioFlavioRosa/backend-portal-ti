"""Remover torre e conceder acesso a ela ao mesmo tempo, com conexões de verdade.

`usuario_escopo.valor` não tem chave estrangeira para `torre`. Sem a trava comum, a
remoção contava zero acessos enquanto a concessão gravava um, e o acesso ficava
apontando para uma torre que não existe. Como o id da torre nasce do nome, uma torre
recriada com o mesmo nome herdaria esse acesso sem ninguém ter concedido.
"""

import threading

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.casos_de_uso import manter_organizacao
from app.dominio.erros import Conflito, NaoEncontrado
from app.esquemas.organizacao import Movimento
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _engine, _esperou_por_lock


@pytest.fixture
def cenario():
    """Comitado: a fixture de sempre faz rollback e nada seria visível para a outra conexão."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        admin = apoio.usuario_com_papel(s, "plataforma")
        alvo = apoio.usuario_com_papel(s, "gestor_torre", irrestrito=False)
        torre = apoio.torre(s)
        s.commit()
        ids = (admin.id, alvo.id, torre.id)
    yield ids
    with _engine.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        c.execute(text("delete from usuario_escopo where usuario_id = :u"), {"u": ids[1]})
        c.execute(text("delete from torre where id = :t"), {"t": ids[2]})
        c.execute(text("delete from usuario where id in (:a, :b)"), {"a": ids[0], "b": ids[1]})


def test_remover_espera_a_concessao_em_andamento_e_ve_o_acesso(cenario):
    admin, alvo, torre = cenario
    desfecho: dict[str, object] = {}

    concessao = _engine.connect()
    transacao = concessao.begin()
    versao = concessao.execute(
        text("select papel_concedido_em from usuario where id = :u"), {"u": alvo}
    ).scalar()
    concessao.execute(
        text(
            "select conceder_acesso(:alvo, :admin, 'gestor_torre', false, false, null, "
            "array[:torre], :versao)"
        ),
        {"alvo": alvo, "admin": admin, "torre": torre, "versao": versao},
    )

    def remover() -> None:
        with Session(bind=_engine) as s:
            try:
                manter_organizacao.remover_torre(s, torre)
                s.commit()
                desfecho["resultado"] = "removida"
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = erro

    t = threading.Thread(target=remover)
    t.start()
    try:
        assert _esperou_por_lock(prazo_segundos=3), "a remoção não esperou a concessão"
    finally:
        transacao.commit()
        concessao.close()
        t.join(timeout=10)

    assert isinstance(desfecho["resultado"], Conflito), desfecho
    assert "1 acesso" in str(desfecho["resultado"])
    with _engine.connect() as c:
        assert c.execute(text("select count(*) from torre where id = :t"), {"t": torre}).scalar()


def test_mover_caixa_que_ja_nao_existe_e_404_e_nao_500():
    with Session(bind=_engine) as s:
        with pytest.raises(NaoEncontrado):
            manter_organizacao._trocar_com_a_vizinha(
                s,
                manter_organizacao.Torre,
                ~manter_organizacao.Torre.business_partners,
                manter_organizacao.ORDEM_DA_TORRE,
                "torre-que-acabou-de-sair",
                Movimento(direcao="anterior"),
            )
