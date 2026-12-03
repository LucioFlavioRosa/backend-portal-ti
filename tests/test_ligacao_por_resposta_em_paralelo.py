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
        usuario = apoio.usuario_com_papel(s, "superusuario")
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


@pytest.fixture
def sistema():
    """Comitado: um sistema registrado de verdade, onde a pergunta de login (s4) vale."""
    from app.casos_de_uso.registrar_ativo import registrar
    from app.esquemas.ativos import RegistroDeAtivo

    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        area = apoio.area(s)
        s.commit()
        autor = carregar(s, usuario.id)
        ficha = registrar(s, RegistroDeAtivo(**apoio.corpo_do_registro(area.id)), autor)
        s.commit()
        ids = (usuario.id, ficha.id, area.id)
    yield ids
    with _engine.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        alvos = {"a": ids[1]}
        tabelas = c.execute(
            text(
                "select table_name from information_schema.columns "
                "where table_schema = 'public' and column_name = 'ativo_id'"
            )
        ).scalars()
        for tabela in tabelas:
            c.execute(text(f"delete from {tabela} where ativo_id = :a"), alvos)  # noqa: S608
        c.execute(text("delete from dependencia where destino_id = :a or origem_id = :a"), alvos)
        c.execute(text("delete from ativo where id = :a or codigo = 'microsoft-entra-id'"), alvos)
        c.execute(text("delete from area where id = :r"), {"r": ids[2]})
        c.execute(text("delete from usuario where id = :u"), {"u": ids[0]})


@pytest.mark.parametrize(
    "valor",
    [
        "SSO pelo Microsoft Entra ID",
        # Gravado sem os espaços: a trava antecipada precisa achar o mesmo provedor.
        "  SSO pelo Microsoft Entra ID  ",
    ],
)
def test_responder_e_ligar_ao_provedor_ao_mesmo_tempo_nao_viram_impasse(sistema, valor):
    """A resposta travava a ficha e depois esperava o provedor; o registro do provedor
    segurava a trava dele e esperava a ficha para criar a ligação. O Postgres desfazia um."""
    from app.casos_de_uso.responder_ficha import responder
    from app.esquemas.ativos import RespostaEdicao

    usuario_id, sistema_id, _ = sistema
    desfecho: dict[str, object] = {}

    registro = Session(bind=_engine, expire_on_commit=False)
    ligacoes_por_resposta._travar_o_provedor(registro, "microsoft-entraid")

    def responder_login() -> None:
        with Session(bind=_engine) as s:
            try:
                autor = carregar(s, usuario_id)
                s.commit()
                resposta = RespostaEdicao(valor=valor, versao=0)
                responder(s, sistema_id, "s4", resposta, autor)
                s.commit()
                desfecho["resposta"] = "ok"
            except Exception as erro:  # noqa: BLE001
                desfecho["resposta"] = erro

    t = threading.Thread(target=responder_login)
    t.start()
    try:
        assert _esperou_por_lock(prazo_segundos=5), "a resposta não esperou o provedor"
        # O registro cria a ligação para o sistema que está sendo respondido.
        provedor = _ativo("Microsoft Entra ID", "microsoft-entra-id")
        registro.add(provedor)
        registro.flush()
        registro.add(
            Dependencia(
                origem_id=provedor.id,
                destino_id=sistema_id,
                tipo="infra",
                situacao="ativa",
                fonte="resposta:s4",
                declarada_no_ativo=sistema_id,
            )
        )
        registro.flush()
        registro.commit()
        desfecho["registro"] = "ok"
    except Exception as erro:  # noqa: BLE001
        desfecho["registro"] = erro
        registro.rollback()
    finally:
        registro.close()
        t.join(timeout=15)

    assert desfecho == {"registro": "ok", "resposta": "ok"}, desfecho


def test_quem_nao_pode_editar_e_recusado_sem_esperar_a_trava_do_provedor(sistema):
    """A permissão vem antes da trava: quem não pode editar não entra na fila do provedor."""
    from app.casos_de_uso.responder_ficha import responder
    from app.dominio.erros import NaoAutorizado
    from app.esquemas.ativos import RespostaEdicao

    _, sistema_id, _ = sistema
    with Session(bind=_engine, expire_on_commit=False) as s:
        leitor = apoio.usuario_com_papel(s, "comum")
        s.commit()
    desfecho: dict[str, object] = {}

    registro = Session(bind=_engine)
    ligacoes_por_resposta._travar_o_provedor(registro, "microsoft-entraid")

    def responder_sem_permissao() -> None:
        with Session(bind=_engine) as s:
            try:
                autor = carregar(s, leitor.id)
                s.commit()
                resposta = RespostaEdicao(valor="SSO pelo Microsoft Entra ID", versao=0)
                responder(s, sistema_id, "s4", resposta, autor)
                desfecho["resposta"] = "gravou"
            except Exception as erro:  # noqa: BLE001
                desfecho["resposta"] = erro

    t = threading.Thread(target=responder_sem_permissao)
    t.start()
    try:
        t.join(timeout=3)
        assert not t.is_alive(), "quem não pode editar ficou esperando a trava do provedor"
        assert isinstance(desfecho["resposta"], NaoAutorizado), desfecho
    finally:
        registro.rollback()
        registro.close()
        t.join(timeout=10)
        with _engine.begin() as c:
            c.execute(text("delete from usuario where id = :u"), {"u": leitor.id})


def test_nao_sei_nao_espera_a_trava_do_provedor(sistema):
    """Não sei não liga a provedor nenhum: o texto que veio junto não pode travar um."""
    from app.casos_de_uso.responder_ficha import responder
    from app.esquemas.ativos import RespostaEdicao

    usuario_id, sistema_id, _ = sistema
    desfecho: dict[str, object] = {}

    registro = Session(bind=_engine)
    ligacoes_por_resposta._travar_o_provedor(registro, "microsoft-entraid")

    def responder_nao_sei() -> None:
        with Session(bind=_engine) as s:
            try:
                autor = carregar(s, usuario_id)
                s.commit()
                resposta = RespostaEdicao(
                    valor="SSO pelo Microsoft Entra ID", nao_sei=True, versao=0
                )
                responder(s, sistema_id, "s4", resposta, autor)
                s.rollback()
                desfecho["resposta"] = "ok"
            except Exception as erro:  # noqa: BLE001
                desfecho["resposta"] = erro

    t = threading.Thread(target=responder_nao_sei)
    t.start()
    try:
        t.join(timeout=3)
        assert not t.is_alive(), 'o "não sei" ficou esperando a trava do provedor'
        assert desfecho["resposta"] == "ok", desfecho
    finally:
        registro.rollback()
        registro.close()
        t.join(timeout=10)


def test_correcao_por_resposta_nao_aponta_para_provedor():
    """`manter_qualidade.corrigir` trava o ativo e só depois chama `responder`.

    Hoje a única correção por resposta é a `o2`, que não liga a provedor. Se ela passar
    a ligar, a trava do provedor viria depois da do ativo e voltaria o impasse: antes de
    mapear a `o2`, `corrigir` precisa tomar a trava do provedor primeiro.
    """
    with _engine.connect() as c:
        perguntas = set(c.execute(text("select pergunta_id from provedor_por_resposta")).scalars())
    assert "o2" not in perguntas
