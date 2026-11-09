"""Responsável informado por nome, em dois salvamentos ao mesmo tempo, com conexões de verdade.

Sem uma trava pelo nome (ou pelo e-mail), os dois não achavam a pessoa e cada um cadastrava
a sua: homônimos que ninguém pediu, ou um 409 no segundo e-mail.
"""

import threading
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.editar_paisagem import editar_paisagem
from app.casos_de_uso.provisionar_usuario import carregar
from app.esquemas.ativos import PaisagemEdicao
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _engine, _esperou_por_lock


def _ativo() -> Ativo:
    s = apoio.sufixo()
    return Ativo(
        codigo=f"T-{uuid4().hex[:12]}",
        nome=f"Ativo {s}",
        nome_normalizado=f"ativo {s}",
        descricao="Ativo do teste de corrida",
        situacao="em-uso",
        versao=1,
    )


@pytest.fixture
def cenario():
    """Comitado: dois ativos e quem os edita."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "plataforma")
        a, b = _ativo(), _ativo()
        s.add_all([a, b])
        s.commit()
        ids = (usuario.id, a.id, b.id)
    marca = apoio.sufixo()
    yield (*ids, marca)
    with _engine.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        dois = {"a": ids[1], "b": ids[2]}
        c.execute(text("delete from ativo_auditoria where ativo_id in (:a, :b)"), dois)
        c.execute(text("delete from ativo where id in (:a, :b)"), dois)
        c.execute(text("delete from pessoa where nome like :m"), {"m": f"%{marca}%"})
        c.execute(text("delete from usuario where id = :u"), {"u": ids[0]})


def _salvar(s: Session, usuario_id, ativo_id, nome: str) -> None:
    autor = carregar(s, usuario_id)
    # `carregar` carimba a linha do usuário: aberta, a outra conexão pararia nela.
    s.commit()
    dados = PaisagemEdicao(versao=1, responsavel_tecnico_informado={"nome": nome})
    editar_paisagem(s, ativo_id, dados, autor)


def test_dois_salvamentos_com_o_mesmo_nome_novo_cadastram_uma_pessoa(cenario):
    usuario_id, a, b, marca = cenario
    nome = f"Pessoa Nova {marca}"
    desfecho: dict[str, object] = {}

    primeiro = Session(bind=_engine, expire_on_commit=False)
    _salvar(primeiro, usuario_id, a, nome)

    def segundo() -> None:
        with Session(bind=_engine) as s:
            try:
                _salvar(s, usuario_id, b, nome)
                s.commit()
                desfecho["ok"] = True
            except Exception as erro:  # noqa: BLE001
                desfecho["ok"] = erro

    t = threading.Thread(target=segundo)
    t.start()
    try:
        assert _esperou_por_lock(prazo_segundos=3), "o segundo salvamento não esperou o primeiro"
    finally:
        primeiro.commit()
        primeiro.close()
        t.join(timeout=10)

    assert desfecho["ok"] is True, desfecho
    with Session(bind=_engine) as s:
        assert s.scalar(select(func.count()).select_from(Pessoa).where(Pessoa.nome == nome)) == 1
        responsaveis = set(
            s.scalars(select(Ativo.responsavel_tecnico_id).where(Ativo.id.in_([a, b])))
        )
    assert len(responsaveis) == 1
