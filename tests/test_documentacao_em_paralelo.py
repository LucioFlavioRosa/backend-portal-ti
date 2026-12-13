"""CA-274: duas versões da documentação ao mesmo tempo, com conexões de verdade.

A fixture comum compartilha uma sessão só; aqui cada pedido tem a sua, e o segundo precisa
esperar a trava do primeiro e sair com 409.
"""

import threading
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, DocumentacaoVersao
from app.casos_de_uso import registrar_versao_da_documentacao as documentacao
from app.casos_de_uso.provisionar_usuario import carregar
from app.dominio.erros import Conflito
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _esperou_por_lock
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)


@pytest.fixture
def cenario():
    """Comitado: a fixture de sempre faz rollback e nada seria visível para a outra conexão."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        sufixo = apoio.sufixo()
        ativo = Ativo(
            codigo=f"T-{uuid4().hex[:12]}",
            nome=f"Ativo {sufixo}",
            nome_normalizado=f"ativo {sufixo}",
            descricao="Ativo do teste de corrida da documentação",
            situacao="em-uso",
            versao=1,
        )
        s.add(ativo)
        s.commit()
        ids = (usuario.id, ativo.id)
    yield ids
    with _engine.begin() as c:
        # Só o superusuário da suíte faz isto: desliga gatilhos e chaves para limpar a trilha.
        c.execute(text("set local session_replication_role = replica"))
        for tabela in ("documentacao_versao", "ativo_auditoria", "ativo_evento"):
            c.execute(text(f"delete from {tabela} where ativo_id = :a"), {"a": ids[1]})
        c.execute(text("delete from ativo where id = :a"), {"a": ids[1]})
        c.execute(text("delete from usuario where id = :u"), {"u": ids[0]})


def test_ca274_duas_versoes_com_a_mesma_versao_atual_uma_vence_e_a_outra_e_409(cenario):
    usuario_id, ativo_id = cenario
    primeira = Session(bind=_engine, expire_on_commit=False)
    autor = carregar(primeira, usuario_id)
    documentacao.registrar_link(primeira, ativo_id, "https://wiki/primeira", 0, autor)
    resultado: dict[str, str] = {}

    def segunda():
        with Session(bind=_engine, expire_on_commit=False) as s:
            try:
                documentacao.registrar_link(s, ativo_id, "https://wiki/segunda", 0, autor)
                s.commit()
                resultado["saida"] = "201"
            except Conflito:
                s.rollback()
                resultado["saida"] = "409"

    fio = threading.Thread(target=segunda, daemon=True)
    fio.start()
    try:
        assert _esperou_por_lock(), "a segunda versão precisa esperar a trava da primeira"
        assert "saida" not in resultado
        primeira.commit()
    finally:
        primeira.close()
    fio.join(timeout=20)
    assert resultado.get("saida") == "409"
    with Session(bind=_engine) as s:
        urls = s.scalars(
            select(DocumentacaoVersao.url).where(DocumentacaoVersao.ativo_id == ativo_id)
        ).all()
        assert urls == ["https://wiki/primeira"]
        total = s.scalar(
            select(func.count())
            .select_from(DocumentacaoVersao)
            .where(DocumentacaoVersao.ativo_id == ativo_id)
        )
        assert total == 1
