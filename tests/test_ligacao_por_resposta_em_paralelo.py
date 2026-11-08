"""Dois provedores equivalentes registrados ao mesmo tempo, com conexões de verdade.

"Microsoft Entra ID" e "Microsoft EntraID" casam com o mesmo provedor do mapa. Sem uma
trava comum, cada registro não via o outro, se achava o único provedor, e as respostas
antigas ganhavam ligação para os dois.
"""

import threading
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, Dependencia, Resposta
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.provisionar_usuario import carregar
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _engine, _esperou_por_lock


def _ativo(nome: str, codigo: str) -> Ativo:
    return Ativo(
        codigo=codigo,
        nome=nome,
        nome_normalizado=nome.lower(),
        descricao="Ativo do teste de corrida",
        situacao="em-uso",
        versao=1,
    )


@pytest.fixture
def cenario():
    """Comitado: uma resposta s4 de antes, esperando o provedor."""
    s_ = uuid4().hex[:8]
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "plataforma")
        quem_respondeu = _ativo(f"Sistema {s_}", f"sistema-{s_}")
        s.add(quem_respondeu)
        s.flush()
        s.add(
            Resposta(
                ativo_id=quem_respondeu.id,
                pergunta_id="s4",
                valor="SSO pelo Microsoft Entra ID",
                origem="declarada",
                versao=1,
            )
        )
        s.commit()
        ids = (usuario.id, quem_respondeu.id)
    yield ids
    with _engine.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        c.execute(text("delete from dependencia where destino_id = :a"), {"a": ids[1]})
        c.execute(text("delete from resposta where ativo_id = :a"), {"a": ids[1]})
        c.execute(
            text(
                "delete from ativo "
                "where id = :a or codigo in ('microsoft-entra-id', 'microsoft-entraid')"
            ),
            {"a": ids[1]},
        )
        c.execute(text("delete from usuario where id = :u"), {"u": ids[0]})


def _registrar(s: Session, usuario_id, nome: str, codigo: str) -> None:
    autor = carregar(s, usuario_id)
    # `carregar` carimba a linha do usuário: aberta, a outra conexão pararia nela, e o
    # teste passaria sem a trava que ele existe para provar.
    s.commit()
    provedor = _ativo(nome, codigo)
    s.add(provedor)
    s.flush()
    ligacoes_por_resposta.ligar_respostas_anteriores(s, provedor, autor)


def test_o_segundo_provedor_equivalente_espera_e_nenhum_dos_dois_ganha_ligacao_dupla(cenario):
    usuario_id, quem_respondeu = cenario
    desfecho: dict[str, object] = {}

    primeiro = Session(bind=_engine, expire_on_commit=False)
    _registrar(primeiro, usuario_id, "Microsoft Entra ID", "microsoft-entra-id")

    def segundo() -> None:
        with Session(bind=_engine) as s:
            try:
                _registrar(s, usuario_id, "Microsoft EntraID", "microsoft-entraid")
                s.commit()
                desfecho["ok"] = True
            except Exception as erro:  # noqa: BLE001
                desfecho["ok"] = erro

    t = threading.Thread(target=segundo)
    t.start()
    try:
        assert _esperou_por_lock(prazo_segundos=3), "o segundo registro não esperou o primeiro"
    finally:
        primeiro.commit()
        primeiro.close()
        t.join(timeout=10)

    assert desfecho["ok"] is True, desfecho
    with Session(bind=_engine) as s:
        origens = list(
            s.scalars(select(Dependencia.origem_id).where(Dependencia.destino_id == quem_respondeu))
        )
    assert len(origens) == 1, "a resposta antiga ganhou ligação para os dois provedores"
