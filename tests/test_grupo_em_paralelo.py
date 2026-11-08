"""Dois cliques em "Conceder acesso" para o mesmo membro, com conexões de verdade."""

import threading
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.casos_de_uso.provisionar_usuario import pre_cadastrar
from tests.test_catalogo_em_paralelo import _engine, _esperou_por_lock


def test_o_segundo_pre_cadastro_simultaneo_devolve_o_mesmo_usuario():
    oid, email = f"oid-{uuid4().hex}", f"{uuid4().hex[:10]}@exemplo.invalid"
    desfecho: dict[str, object] = {}

    primeiro = Session(bind=_engine)
    id_do_primeiro = pre_cadastrar(primeiro, entra_object_id=oid, email=email, nome="Membro")

    def segundo() -> None:
        with Session(bind=_engine) as s:
            try:
                desfecho["id"] = pre_cadastrar(s, entra_object_id=oid, email=email, nome="Membro")
                s.commit()
            except Exception as erro:  # noqa: BLE001
                desfecho["id"] = erro

    t = threading.Thread(target=segundo)
    t.start()
    try:
        assert _esperou_por_lock(prazo_segundos=5), "o segundo não esperou o índice único"
    finally:
        primeiro.commit()
        primeiro.close()
        t.join(timeout=10)
    try:
        assert desfecho["id"] == id_do_primeiro, desfecho
    finally:
        with _engine.begin() as c:
            c.execute(text("delete from usuario where entra_object_id = :o"), {"o": oid})


def test_usuario_continua_unico_por_oid():
    """O índice único é o que fecha a corrida: sem ele, a correção não teria onde se apoiar."""
    assert Usuario.__table__.c.entra_object_id.unique
