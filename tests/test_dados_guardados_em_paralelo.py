"""Envio único, com conexões de verdade: duas pessoas confirmam as duas pontas de uma ligação.

CA-2: a ligação cujas duas pontas esperavam uma sugestão entra quando as duas são confirmadas,
mesmo ao mesmo tempo. Dados sintéticos.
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


@pytest.fixture
def ligacao_com_duas_pontas_pendentes():
    """Comitado: a ligação `cat.a → cat.b` guardada, cada ponta sugerida a um ativo."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        origem, destino = _ativo(s), _ativo(s)
        _sugerir(s, origem, "cat.a")
        _sugerir(s, destino, "cat.b")
        imp = ImportacaoDaVarredura(
            tipo="bruta", nome_do_arquivo="paralelo.csv", sha256="0" * 64, tamanho=1, linhas=1,
            resumo_da_simulacao={}, relatorio_da_simulacao=b"", simulada_por=usuario.id,
        )
        s.add(imp)
        s.flush()
        ponta, outra = ["databricks_schema:cat.a"], ["databricks_schema:cat.b"]
        s.add(DadoDaSugestao(
            importacao_id=imp.id, papel=PENDENTE, chaves_da_ponta=ponta, chaves_da_outra=outra,
            grupo="ligacao_databricks", chave="cat.a.t>cat.b.t", fonte="databricks",
            coletado_em=COLETA, contagens={"eventos": 3},
            assinatura=assinatura_do_dado(PENDENTE, "paralelo"),
            guardado_ate=datetime.now(UTC) + timedelta(days=30),
        ))
        s.commit()
        ids = (usuario.id, origem.id, destino.id, imp.id)
    yield ids
    usuario_id, origem_id, destino_id, iid = ids
    with _engine.begin() as c:
        # Só o superusuário da suíte faz isto: desliga gatilhos e chaves para limpar a trilha.
        c.execute(text("set local session_replication_role = replica"))
        ativos = {"a": origem_id, "b": destino_id}
        c.execute(text("delete from dependencia where origem_id in (:a, :b)"), ativos)
        for tabela in (
            "ativo_auditoria", "ativo_evento", "ativo_identificador", "sugestao_de_identificador"
        ):
            c.execute(text(f"delete from {tabela} where ativo_id in (:a, :b)"), ativos)
        c.execute(text("delete from dado_da_sugestao where importacao_id = :i"), {"i": iid})
        c.execute(text("delete from importacao_da_varredura where id = :i"), {"i": iid})
        c.execute(text("delete from ativo where id in (:a, :b)"), ativos)
        c.execute(text("delete from usuario where id = :u"), {"u": usuario_id})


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


def test_ca2_as_duas_pontas_confirmadas_ao_mesmo_tempo_fazem_a_ligacao_entrar(
    ligacao_com_duas_pontas_pendentes,
):
    usuario_id, origem_id, destino_id, _ = ligacao_com_duas_pontas_pendentes
    desfecho: dict[str, object] = {}

    primeira = Session(bind=_engine, expire_on_commit=False)
    autor = carregar(primeira, usuario_id)
    primeira.commit()  # `carregar` carimba a linha do usuário: aberta, a outra pararia nela.
    _confirmar(primeira, origem_id, "cat.a", autor)

    def segunda() -> None:
        with Session(bind=_engine, expire_on_commit=False) as s:
            quem = carregar(s, usuario_id)
            s.commit()
            try:
                _confirmar(s, destino_id, "cat.b", quem)
                s.commit()
                desfecho["resultado"] = "confirmou"
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = f"QUEBROU: {type(erro).__name__}: {erro}"

    fio = threading.Thread(target=segunda, daemon=True)
    fio.start()
    try:
        esperou = _esperou_por_lock(prazo_segundos=3)
    finally:
        primeira.commit()
        primeira.close()
        fio.join(timeout=20)
    assert not fio.is_alive(), "travou"
    assert desfecho.get("resultado") == "confirmou", desfecho
    assert esperou, "a segunda confirmação não esperou a linha travada pela primeira"
    with Session(bind=_engine) as s:
        ligacoes = s.scalars(
            select(Dependencia).where(
                Dependencia.origem_id == origem_id, Dependencia.destino_id == destino_id
            )
        ).all()
    assert len(ligacoes) == 1
    assert ligacoes[0].a_confirmar
