"""Corridas do catálogo, com conexões de verdade: decidir o radar, ligar e aceitar exceção."""

import threading
import time
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoFuncao,
    AtivoHospedagem,
    AtivoTecnologia,
    Resposta,
    SeloQuebra,
    Tecnologia,
)
from app.casos_de_uso import manter_catalogo, manter_qualidade
from app.casos_de_uso.provisionar_usuario import carregar
from app.dominio.dependencias import SEM_DADOS
from app.dominio.erros import Conflito
from app.esquemas.catalogo import (
    EdicaoDeTecnologia,
    ExcecaoEntrada,
    LigacaoDeTecnologias,
    RadarEdicao,
)
from tests import apoio_de_ativos as apoio
from tests.test_e2e_postgres import URL

_engine = create_engine(URL, pool_pre_ping=True)


def _tecnologia() -> Tecnologia:
    s = apoio.sufixo()
    return Tecnologia(
        tipo="banco",
        produto=f"Banco {s}",
        versao="1",
        chave_normalizada=f"banco {s}|1",
        fonte_da_data="página do fabricante",
    )


@pytest.fixture
def cenario():
    """Comitado: a fixture de sempre faz rollback e nada seria visível para a outra conexão."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        s_ = apoio.sufixo()
        ativo = Ativo(
            codigo=f"T-{uuid4().hex[:12]}",
            nome=f"Ativo {s_}",
            nome_normalizado=f"ativo {s_}",
            descricao="Ativo do teste de corrida",
            situacao="em-uso",
            versao=1,
            # Registrado depois de qualquer decisão: é o caso em que `proibido` barra.
            criado_em=datetime.now(UTC) + timedelta(days=1),
        )
        tecnologia = _tecnologia()
        s.add_all([ativo, tecnologia])
        s.commit()
        ids = (usuario.id, ativo.id, tecnologia.id)
    yield ids
    with _engine.begin() as c:
        # Só o superusuário da suíte faz isto: desliga gatilhos e chaves para limpar a trilha.
        c.execute(text("set local session_replication_role = replica"))
        for tabela in (
            "ativo_auditoria",
            "ativo_evento",
            "ativo_tecnologia",
            "excecao_de_tecnologia",
            "selo_quebra",
            "selo_aprovacao",
            "ativo_hospedagem",
            "resposta",
        ):
            c.execute(text(f"delete from {tabela} where ativo_id = :a"), {"a": ids[1]})
        c.execute(text("delete from ativo where id = :a"), {"a": ids[1]})
        c.execute(text("delete from tecnologia where id = :t"), {"t": ids[2]})
        c.execute(text("delete from usuario where id = :u"), {"u": ids[0]})


def _esperou_por_lock(quantos: int = 1, prazo_segundos: float = 10.0) -> bool:

    """Prova que a outra transação parou de fato; dormir um tempo fixo não distingue."""
    limite = time.monotonic() + prazo_segundos
    while time.monotonic() < limite:
        with _engine.connect() as c:
            parados = c.execute(
                text(
                    "select count(*) from pg_stat_activity "
                    "where datname = current_database() and wait_event_type = 'Lock'"
                )
            ).scalar()
        if parados >= quantos:
            return True
        time.sleep(0.05)
    return False


def test_ligar_espera_a_decisao_em_andamento_e_respeita_o_proibido(cenario):
    usuario_id, ativo_id, tecnologia_id = cenario
    desfecho: dict[str, object] = {}

    decisao = Session(bind=_engine, expire_on_commit=False)
    autor = carregar(decisao, usuario_id)
    decisao.commit()  # `carregar` carimba a linha do usuário: aberta, a outra pararia nela.
    manter_catalogo.definir_radar(
        decisao, tecnologia_id, RadarEdicao(versao_registro=1, radar="proibido"), autor
    )

    def ligar() -> None:
        with Session(bind=_engine, expire_on_commit=False) as s:
            quem = carregar(s, usuario_id)
            s.commit()
            try:
                manter_catalogo.ligar_ao_ativo(
                    s,
                    ativo_id,
                    LigacaoDeTecnologias(versao=1, tecnologias=[tecnologia_id]),
                    quem,
                )
                s.commit()
                desfecho["resultado"] = "ligou"
            except Conflito as erro:
                desfecho["resultado"] = str(erro)

    fio = threading.Thread(target=ligar, daemon=True)
    fio.start()
    try:
        assert _esperou_por_lock(), "a ligação não esperou a decisão: o teste não provaria nada"
    finally:
        decisao.commit()
        decisao.close()
    fio.join(timeout=20)
    assert not fio.is_alive(), "travou"
    assert "proibida" in str(desfecho.get("resultado"))


def _em_fila_atras_de_quem_segura_o_ativo(cenario, primeira, segunda) -> list[str]:
    """`primeira` entra na fila do ativo, `segunda` trava a tecnologia e entra atrás.

    Quando o ativo é solto, `primeira` passa. Se ela então precisar de algo que `segunda`
    segura, as duas se fecham em ciclo: é o deadlock que viraria 500.
    """
    usuario_id, ativo_id, tecnologia_id = cenario
    with Session(bind=_engine) as s:
        s.add(
            AtivoTecnologia(
                ativo_id=ativo_id,
                tecnologia_id=tecnologia_id,
                origem="pessoa",
                ligada_por=usuario_id,
            )
        )
        s.commit()

    quebrou: list[str] = []

    def correr(acao):
        with Session(bind=_engine, expire_on_commit=False) as s:
            quem = carregar(s, usuario_id)
            s.commit()
            try:
                acao(s, quem)
                s.commit()
            except Exception as erro:  # noqa: BLE001 - o teste julga o que escapou
                quebrou.append(f"{type(erro).__name__}: {erro}")

    segura = Session(bind=_engine)
    segura.get(Ativo, ativo_id, with_for_update=True)
    fios = [threading.Thread(target=correr, args=(a,), daemon=True) for a in (primeira, segunda)]
    try:
        fios[0].start()
        assert _esperou_por_lock(1), "a primeira não entrou na fila"
        fios[1].start()
        assert _esperou_por_lock(2), "a segunda não entrou na fila"
    finally:
        segura.commit()
        segura.close()
    for f in fios:
        f.join(timeout=30)
        assert not f.is_alive(), "travou"
    return quebrou


def _decidir(tecnologia_id):
    def decidir(s, quem):
        manter_catalogo.definir_radar(
            s, tecnologia_id, RadarEdicao(versao_registro=1, radar="evitar"), quem
        )

    return decidir


def test_ligar_e_decidir_o_radar_ao_mesmo_tempo_nao_dao_deadlock(cenario):
    _, ativo_id, tecnologia_id = cenario

    def ligar(s, quem):
        manter_catalogo.ligar_ao_ativo(
            s, ativo_id, LigacaoDeTecnologias(versao=1, tecnologias=[tecnologia_id]), quem
        )

    assert not _em_fila_atras_de_quem_segura_o_ativo(cenario, ligar, _decidir(tecnologia_id))


def test_aceitar_excecao_e_decidir_o_radar_ao_mesmo_tempo_nao_dao_deadlock(cenario):
    _, ativo_id, tecnologia_id = cenario
    ate = (datetime.now(UTC) + timedelta(days=30)).date()

    def aceitar(s, quem):
        manter_catalogo.aceitar_excecao(
            s,
            ativo_id,
            ExcecaoEntrada(
                tecnologia_id=tecnologia_id, valida_ate=ate, justificativa="Migração planejada"
            ),
            quem,
        )

    assert not _em_fila_atras_de_quem_segura_o_ativo(cenario, aceitar, _decidir(tecnologia_id))


def test_mudar_a_data_enquanto_aprovam_nao_perde_a_quebra(cenario):
    """Sem travar os ativos, a aprovação em andamento ficaria de fora das quebras."""
    usuario_id, ativo_id, tecnologia_id = cenario
    with Session(bind=_engine) as s:
        a = s.get(Ativo, ativo_id)
        a.natureza, a.modelo_gestao, a.profundidade = "produto_mercado", "ti", "basica"
        # Os campos da Camada 1, funções incluídas: sem eles o selo não aprova (§6.4).
        torre = apoio.torre(s)
        a.torre_id, a.n2_id = torre.id, apoio.n2(s, torre.id).id
        a.responsavel_tecnico_id = apoio.pessoa(s).id
        a.responsavel_negocio_id = apoio.pessoa(s).id
        a.criticidade, a.tolerancia = "Média", "Até 1 dia"
        # Os dados do modal de registro também contam (Rodada AL, Q13).
        a.familia, a.owner_id = "Família", apoio.pessoa(s).id
        a.respostas_do_registro = {**(a.respostas_do_registro or {}), "fornecedor": "Fornecedor"}
        a.bp_nao_se_aplica, a.acesso_canal = True, "servicenow"
        s.add(AtivoHospedagem(ativo_id=ativo_id, hospedagem="azure"))
        a.hospedagem_confirmada = True
        s.add(AtivoFuncao(ativo_id=ativo_id, funcao_id="P001"))
        # As obrigatórias do registro valem também na Básica (decisão de 11/12/2026).
        for pid, valor in {
            "d1": SEM_DADOS,
            "o2": "Equipe interna da Aegea",
            "i10": "Sim",
            "s4": "SSO pelo Microsoft Entra ID",
        }.items():
            s.add(
                Resposta(
                    ativo_id=ativo_id, pergunta_id=pid, valor=valor, origem="declarada", versao=1
                )
            )
        s.add(
            AtivoTecnologia(
                ativo_id=ativo_id,
                tecnologia_id=tecnologia_id,
                origem="pessoa",
                ligada_por=usuario_id,
            )
        )
        s.commit()

    aprovando = Session(bind=_engine, expire_on_commit=False)
    quem = carregar(aprovando, usuario_id)
    aprovando.commit()
    try:
        manter_qualidade.aprovar_selo(aprovando, ativo_id, quem)
    except Exception:
        # Sem isto, a trava do ativo ficaria presa e a limpeza da fixture esperaria para sempre.
        aprovando.rollback()
        aprovando.close()
        raise
    quebrou: list[str] = []

    def mudar_a_data():
        with Session(bind=_engine, expire_on_commit=False) as s:
            autor = carregar(s, usuario_id)
            s.commit()
            try:
                manter_catalogo.editar(
                    s,
                    tecnologia_id,
                    EdicaoDeTecnologia(versao_registro=1, fim_suporte_padrao=date(2020, 1, 1)),
                    autor,
                )
                s.commit()
            except Exception as erro:  # noqa: BLE001 - o teste julga o que escapou
                quebrou.append(f"{type(erro).__name__}: {erro}")

    fio = threading.Thread(target=mudar_a_data, daemon=True)
    fio.start()
    try:
        assert _esperou_por_lock(), "a data não esperou a aprovação: o teste não provaria nada"
    finally:
        aprovando.commit()
        aprovando.close()
    fio.join(timeout=20)
    assert not fio.is_alive(), "travou"
    assert not quebrou, quebrou
    with Session(bind=_engine) as s:
        motivos = list(s.scalars(select(SeloQuebra.motivo).where(SeloQuebra.ativo_id == ativo_id)))
    assert len(motivos) == 1
    assert "Data de fim de suporte" in motivos[0]