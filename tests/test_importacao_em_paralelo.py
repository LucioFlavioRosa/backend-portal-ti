"""Importação pela tela (U1): duas aplicações ao mesmo tempo, com transações de verdade.

A fixture comum compartilha uma sessão só e não sobrepõe pedidos; aqui cada um tem a sua, e a
segunda precisa esperar a trava da primeira e sair com 409.
"""

import threading
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import ImportacaoDaVarredura
from app.casos_de_uso import importar_pela_tela
from app.dominio.erros import Conflito
from tests.test_catalogo_em_paralelo import _esperou_por_lock
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)
#: Só linhas de ativo inexistente: a aplicação não toca ficha nenhuma.
_ARQUIVO = (
    b"ativo;alvo;valor;fonte;coletado_em;evidencia\n"
    b"nao-existe-paralelo;resposta:s2;Brasil;azure;2026-11-10;\n"
)


@pytest.fixture
def simulada():
    sufixo = uuid.uuid4().hex[:8]
    with Session(bind=_engine, expire_on_commit=False) as s:
        u = Usuario(
            entra_object_id=f"paralelo-{sufixo}",
            email=f"p{sufixo}@exemplo.invalid",
            nome="Paralelo",
        )
        s.add(u)
        s.flush()
        saida = importar_pela_tela.simular(s, "paralelo.csv", _ARQUIVO, SimpleNamespace(id=u.id))
        s.commit()
    try:
        yield saida.id, u.id
    finally:
        with _engine.begin() as c:
            c.execute(delete(ImportacaoDaVarredura).where(ImportacaoDaVarredura.id == saida.id))
            c.execute(delete(Usuario).where(Usuario.id == u.id))


def test_duas_aplicacoes_ao_mesmo_tempo_uma_vence_e_a_outra_e_409(simulada):
    iid, uid = simulada
    autor = SimpleNamespace(id=uid)
    primeira = Session(bind=_engine, expire_on_commit=False)
    importar_pela_tela.aplicar(primeira, iid, _ARQUIVO, autor)  # segura a trava até o commit
    resultado: dict[str, object] = {}

    def segunda():
        with Session(bind=_engine, expire_on_commit=False) as s:
            try:
                importar_pela_tela.aplicar(s, iid, _ARQUIVO, autor)
                s.commit()
                resultado["saida"] = "aplicou"
            except Conflito:
                s.rollback()
                resultado["saida"] = "409"

    fio = threading.Thread(target=segunda, daemon=True)
    fio.start()
    try:
        assert _esperou_por_lock(), "a segunda aplicação precisa esperar a trava da primeira"
        assert "saida" not in resultado
        primeira.commit()
    finally:
        primeira.close()
    fio.join(timeout=20)
    assert resultado.get("saida") == "409"
    with Session(bind=_engine) as s:
        registro = s.get(ImportacaoDaVarredura, iid)
        assert registro.situacao == "aplicada"
        assert (
            s.scalar(
                select(func.count())
                .select_from(ImportacaoDaVarredura)
                .where(ImportacaoDaVarredura.id == iid)
            )
            == 1
        )
