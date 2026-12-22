"""Envio único, com conexões de verdade: duas pessoas confirmam sugestões ao mesmo tempo.

CA-2: a ligação cujas duas pontas esperavam uma sugestão entra quando as duas são confirmadas,
mesmo ao mesmo tempo; e duas confirmações de schemas diferentes que mandam dados ao mesmo dono
do aplicativo não apagam uma a outra da fotografia dele. Dados sintéticos.
"""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoIdentificador,
    DadoDaSugestao,
    Dependencia,
    DetalheDaVarredura,
    ImportacaoDaVarredura,
)
from app.casos_de_uso.casar_com_ativos import sugerir_identificador
from app.casos_de_uso.dados_da_sugestao import PENDENTE, assinatura_do_dado
from app.casos_de_uso.entrar_dados_guardados import entrar_dados_guardados
from app.casos_de_uso.provisionar_usuario import carregar
from app.dominio.casamento_da_varredura import Casamento, ChaveTecnica, ResultadoDoCasamento
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _engine, _esperou_por_lock

COLETA = date(2026, 11, 4)


def _ativo(s: Session) -> Ativo:
    sufixo = apoio.sufixo()
    a = Ativo(
        codigo=f"T-{uuid4().hex[:12]}",
        nome=f"Ativo paralelo {sufixo}",
        nome_normalizado=f"ativo paralelo {sufixo}",
        descricao="Ativo do teste de corrida do envio único",
        situacao="em-uso",
        versao=1,
    )
    s.add(a)
    s.flush()
    return a


def _sugerir(s: Session, ativo: Ativo, valor: str) -> None:
    sugerir_identificador(
        s,
        Casamento(
            ResultadoDoCasamento.POR_NOME_PARECIDO,
            ativo_id=ativo.id,
            semelhanca=0.7,
            sugestao=ChaveTecnica("databricks_schema", valor),
            nome_na_varredura=ativo.nome,
        ),
        fonte="databricks",
        coletado_em=COLETA,
    )


def _importacao(s: Session, usuario_id: UUID) -> ImportacaoDaVarredura:
    imp = ImportacaoDaVarredura(
        tipo="bruta", nome_do_arquivo="paralelo.csv", sha256="0" * 64, tamanho=1, linhas=1,
        resumo_da_simulacao={}, relatorio_da_simulacao=b"", simulada_por=usuario_id,
    )
    s.add(imp)
    s.flush()
    return imp


def _guardar(s: Session, imp: ImportacaoDaVarredura, **achado: object) -> None:
    """Uma linha guardada à espera de sugestão, da importação `imp`, válida por 30 dias."""
    s.add(DadoDaSugestao(
        importacao_id=imp.id, papel=PENDENTE, fonte="databricks", coletado_em=COLETA,
        assinatura=assinatura_do_dado(PENDENTE, "paralelo", achado["chave"]),
        guardado_ate=datetime.now(UTC) + timedelta(days=30), **achado,
    ))


def _limpar(usuario_id: UUID, iid: UUID, ativos: list[UUID]) -> None:
    with _engine.begin() as c:
        # Só o superusuário da suíte faz isto: desliga gatilhos e chaves para limpar a trilha.
        c.execute(text("set local session_replication_role = replica"))
        ids = {"ids": ativos}
        c.execute(text("delete from dependencia where origem_id = any(:ids)"), ids)
        for tabela in (
            "ativo_auditoria", "ativo_evento", "ativo_identificador", "sugestao_de_identificador",
            "detalhe_da_varredura", "uso_por_fonte",
        ):
            c.execute(text(f"delete from {tabela} where ativo_id = any(:ids)"), ids)
        c.execute(text("delete from dado_da_sugestao where importacao_id = :i"), {"i": iid})
        c.execute(text("delete from importacao_da_varredura where id = :i"), {"i": iid})
        c.execute(text("delete from ativo where id = any(:ids)"), ids)
        c.execute(text("delete from usuario where id = :u"), {"u": usuario_id})


@pytest.fixture
def ligacao_com_duas_pontas_pendentes():
    """Comitado: a ligação `cat.a → cat.b` guardada, cada ponta sugerida a um ativo."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        origem, destino = _ativo(s), _ativo(s)
        _sugerir(s, origem, "cat.a")
        _sugerir(s, destino, "cat.b")
        imp = _importacao(s, usuario.id)
        _guardar(
            s, imp, chaves_da_ponta=["databricks_schema:cat.a"],
            chaves_da_outra=["databricks_schema:cat.b"], grupo="ligacao_databricks",
            chave="cat.a.t>cat.b.t", contagens={"eventos": 3},
        )
        s.commit()
        ids = (usuario.id, origem.id, destino.id, imp.id)
    yield ids
    usuario_id, origem_id, destino_id, iid = ids
    _limpar(usuario_id, iid, [origem_id, destino_id])


@pytest.fixture
def dois_schemas_do_mesmo_aplicativo():
    """Comitado: o aplicativo do dono usa `cat.a` e `cat.b`, cada schema sugerido a um ativo."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        um, outro, dono = _ativo(s), _ativo(s), _ativo(s)
        _sugerir(s, um, "cat.a")
        _sugerir(s, outro, "cat.b")
        imp = _importacao(s, usuario.id)
        for schema in ("cat.a", "cat.b"):
            _guardar(
                s, imp, ativo_id=dono.id, chaves_da_ponta=[],
                chaves_da_outra=[f"databricks_schema:{schema}"], grupo="detalhe_databricks",
                chave=f"tabela_do_aplicativo:{schema}.tabela",
                contagens={"acessos": 3, "leitura": 1, "escrita": 0},
            )
        s.commit()
        ids = (usuario.id, um.id, outro.id, dono.id, imp.id)
    yield ids
    usuario_id, um_id, outro_id, dono_id, iid = ids
    _limpar(usuario_id, iid, [um_id, outro_id, dono_id])


def _confirmar(s: Session, ativo_id: UUID, valor: str, autor) -> None:
    """O que a confirmação faz: grava o identificador, tira a sugestão e faz o guardado entrar."""
    s.get(Ativo, ativo_id, with_for_update=True)
    s.add(AtivoIdentificador(
        ativo_id=ativo_id, tipo="databricks_schema", valor=valor, valor_normalizado=valor
    ))
    s.execute(
        text("delete from sugestao_de_identificador where ativo_id = :a and valor = :v"),
        {"a": ativo_id, "v": valor},
    )
    s.flush()
    entrar_dados_guardados(s, [f"databricks_schema:{valor}"], autor)


def _confirmar_ao_mesmo_tempo(
    usuario_id: UUID, primeira: tuple[UUID, str], segunda: tuple[UUID, str]
) -> bool:
    """A primeira confirma e segura a transação; a segunda confirma enquanto isso.

    Returns:
        Se a segunda esperou uma trava da primeira.
    """
    desfecho: dict[str, object] = {}
    aberta = Session(bind=_engine, expire_on_commit=False)
    autor = carregar(aberta, usuario_id)
    aberta.commit()  # `carregar` carimba a linha do usuário: aberta, a outra pararia nela.
    _confirmar(aberta, *primeira, autor)

    def outra() -> None:
        with Session(bind=_engine, expire_on_commit=False) as s:
            quem = carregar(s, usuario_id)
            s.commit()
            try:
                _confirmar(s, *segunda, quem)
                s.commit()
                desfecho["resultado"] = "confirmou"
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = f"QUEBROU: {type(erro).__name__}: {erro}"

    fio = threading.Thread(target=outra, daemon=True)
    fio.start()
    try:
        esperou = _esperou_por_lock(prazo_segundos=3)
    finally:
        aberta.commit()
        aberta.close()
        fio.join(timeout=20)
    assert not fio.is_alive(), "travou"
    assert desfecho.get("resultado") == "confirmou", desfecho
    return esperou


def test_ca2_as_duas_pontas_confirmadas_ao_mesmo_tempo_fazem_a_ligacao_entrar(
    ligacao_com_duas_pontas_pendentes,
):
    usuario_id, origem_id, destino_id, _ = ligacao_com_duas_pontas_pendentes
    esperou = _confirmar_ao_mesmo_tempo(
        usuario_id, (origem_id, "cat.a"), (destino_id, "cat.b")
    )
    assert esperou, "a segunda confirmação não esperou a linha travada pela primeira"
    with Session(bind=_engine) as s:
        ligacoes = s.scalars(
            select(Dependencia).where(
                Dependencia.origem_id == origem_id, Dependencia.destino_id == destino_id
            )
        ).all()
    assert len(ligacoes) == 1
    assert ligacoes[0].a_confirmar


def test_ca2_duas_confirmacoes_ao_mesmo_tempo_nao_apagam_uma_a_outra_no_dono_do_aplicativo(
    dois_schemas_do_mesmo_aplicativo,
):
    usuario_id, um_id, outro_id, dono_id, _ = dois_schemas_do_mesmo_aplicativo
    esperou = _confirmar_ao_mesmo_tempo(usuario_id, (um_id, "cat.a"), (outro_id, "cat.b"))
    assert esperou, "a segunda confirmação não esperou a trava do dono do aplicativo"
    with Session(bind=_engine) as s:
        tabelas = set(s.scalars(
            select(DetalheDaVarredura.nome).where(
                DetalheDaVarredura.ativo_id == dono_id, DetalheDaVarredura.objeto == "tabela"
            )
        ))
    assert tabelas == {"cat.a.tabela", "cat.b.tabela"}
