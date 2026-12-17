"""Duas escritas no Mapa de funções ao mesmo tempo, com conexões de verdade (CA-413).

Cadastrar, mudar de divisão e reordenar usam a mesma fila. Sem a trava comum, o cadastro
calculava a posição do fim enquanto a reordenação renumerava, e duas caixas ficavam com a
mesma posição; e duas reordenações liam a fila velha e uma se perdia.
"""

import io
import threading
import time
from collections.abc import Callable
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import AtivoFuncao
from app.banco.tabelas_vocabulario import Funcao
from app.casos_de_uso import (
    exportar_planilha_de_ativos,
    importar_planilha_de_ativos,
    planilha_de_ativos,
    provisionar_usuario,
)
from app.casos_de_uso import manter_mapa_de_funcoes as caso
from app.dominio import planilha_de_ativos as p
from app.dominio.erros import Conflito
from app.esquemas.mapa_de_funcoes import DivisaoNova, SubdivisaoEdicao, SubdivisaoNova
from app.esquemas.organizacao import Movimento
from tests import apoio_de_ativos as apoio
from tests.test_catalogo_em_paralelo import _engine
from tests.test_planilha_de_ativos import _rotulo


@pytest.fixture
def fila():
    """Uma divisão comitada com A e B: a fixture de sempre faz rollback e a outra não veria."""
    with Session(bind=_engine, expire_on_commit=False) as s:
        divisao = caso.cadastrar_divisao(s, DivisaoNova(nome=f"Fila {apoio.sufixo()}"))
        ids = [
            caso.cadastrar_subdivisao(
                s, SubdivisaoNova(divisao_id=divisao.id, nome=f"Caixa {apoio.sufixo()}")
            ).id
            for _ in range(2)
        ]
        s.commit()
    yield divisao.id, ids
    with _engine.begin() as c:
        c.execute(text("delete from funcao where bloco_id = :d"), {"d": divisao.id})
        c.execute(text("delete from bloco_de_capability where id = :d"), {"d": divisao.id})


def _subdivisoes(divisao_id: str) -> list[tuple[str, int, int]]:
    with _engine.connect() as c:
        return [
            tuple(linha)
            for linha in c.execute(
                text("select id, ordem, versao from funcao where bloco_id = :d order by ordem, id"),
                {"d": divisao_id},
            )
        ]


def _pid(s: Session) -> int:
    return s.execute(text("select pg_backend_pid()")).scalar_one()


def _esperou_por(quem_espera: Callable[[], int | None], quem_trava: int) -> bool:
    """Prova que a conexão `quem_espera` está presa atrás de `quem_trava`, e não de outra."""
    limite = time.monotonic() + 5
    while time.monotonic() < limite:
        pid = quem_espera()
        if pid is not None:
            with _engine.connect() as c:
                bloqueadores = c.execute(
                    text("select pg_blocking_pids(:p)"), {"p": pid}
                ).scalar_one()
            if quem_trava in bloqueadores:
                return True
        time.sleep(0.05)
    return False


def _em_paralelo(primeira, segunda) -> dict[str, object]:
    """Roda `primeira` sem comitar, `segunda` numa thread, e prova que a segunda esperou."""
    desfecho: dict[str, object] = {}
    s1 = Session(bind=_engine)
    primeira(s1)
    pid_da_primeira = _pid(s1)

    def rodar() -> None:
        with Session(bind=_engine) as s2:
            desfecho["pid"] = _pid(s2)
            try:
                desfecho["resultado"] = segunda(s2)
                s2.commit()
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = erro

    t = threading.Thread(target=rodar)
    t.start()
    try:
        assert _esperou_por(lambda: desfecho.get("pid"), pid_da_primeira), (
            "a segunda escrita não esperou a primeira"
        )
    finally:
        s1.commit()
        s1.close()
        t.join(timeout=10)
    assert not t.is_alive(), "a segunda escrita não terminou"
    return desfecho


def test_cadastrar_durante_a_reordenacao_vai_para_o_fim_sem_empatar(fila):
    divisao_id, (a, _b) = fila
    desfecho = _em_paralelo(
        lambda s: caso.mover(s, "subdivisoes", a, Movimento(direcao="seguinte")),
        lambda s: caso.cadastrar_subdivisao(
            s, SubdivisaoNova(divisao_id=divisao_id, nome=f"Nova {apoio.sufixo()}")
        ),
    )
    assert not isinstance(desfecho["resultado"], Exception), desfecho
    ordens = [o for _, o, _ in _subdivisoes(divisao_id)]
    assert ordens == [1, 2, 3]
    assert _subdivisoes(divisao_id)[-1][0] == desfecho["resultado"].id


def test_duas_reordenacoes_ao_mesmo_tempo_nao_perdem_movimento_nem_versao(fila):
    divisao_id, (a, b) = fila
    with Session(bind=_engine) as s:
        c = caso.cadastrar_subdivisao(
            s, SubdivisaoNova(divisao_id=divisao_id, nome=f"Caixa {apoio.sufixo()}")
        ).id
        s.commit()
    versao_de_a = next(v for i, _, v in _subdivisoes(divisao_id) if i == a)
    seguinte = Movimento(direcao="seguinte")
    desfecho = _em_paralelo(
        lambda s: caso.mover(s, "subdivisoes", a, seguinte),
        lambda s: caso.mover(s, "subdivisoes", a, seguinte),
    )
    assert not isinstance(desfecho["resultado"], Exception), desfecho
    depois = _subdivisoes(divisao_id)
    assert [i for i, _, _ in depois] == [b, c, a]
    assert next(v for i, _, v in depois if i == a) == versao_de_a + 2


# -- planilha: download e importação ao mesmo tempo que o mapa --------------------------------


def _ativo_comitado(c, id: str, nome: str, funcao: str) -> str:
    codigo = f"T-{uuid4().hex[:8]}"
    c.execute(
        text(
            "insert into ativo (id, codigo, nome, nome_normalizado, descricao, situacao, versao, "
            "funcoes_confirmadas) values "
            "(:id, :codigo, :nome, lower(:nome), 'Ativo do teste do mapa', 'em-uso', 1, true)"
        ),
        {"id": id, "codigo": codigo, "nome": nome},
    )
    c.execute(
        text("insert into ativo_funcao (ativo_id, funcao_id) values (:a, :f)"),
        {"a": id, "f": funcao},
    )
    return codigo


@pytest.fixture
def ativos_da_p075():
    """Dois ativos comitados ligados à P075 (id do primeiro < id do segundo) e um superusuário."""
    ids = sorted(str(uuid4()) for _ in range(2))
    with _engine.begin() as c:
        p075 = c.execute(text("select * from funcao where id = 'P075'")).mappings().one()
        # Pela ordem do nome, a planilha traz o de id maior primeiro.
        codigos = [
            _ativo_comitado(c, ids[0], f"Zeta {apoio.sufixo()}", "P075"),
            _ativo_comitado(c, ids[1], f"Alfa {apoio.sufixo()}", "P075"),
        ]
    with Session(bind=_engine, expire_on_commit=False) as s:
        usuario = apoio.usuario_com_papel(s, "superusuario")
        s.commit()
        autor = provisionar_usuario.carregar(s, usuario.id)
    yield ids, codigos, autor
    with _engine.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        for tabela in ("ativo_evento", "ativo_auditoria", "ativo_funcao"):
            c.execute(
                text(f"delete from {tabela} where ativo_id = any(cast(:i as uuid[]))"),  # noqa: S608
                {"i": ids},
            )
        c.execute(text("delete from ativo where id = any(cast(:i as uuid[]))"), {"i": ids})
        c.execute(
            text(
                "update funcao set nome = :nome, nome_normalizado = :nome_normalizado, "
                "versao = :versao, atualizado_em = :atualizado_em where id = 'P075'"
            ),
            dict(p075),
        )
        c.execute(text("delete from usuario_escopo where usuario_id = :u"), {"u": usuario.id})
        c.execute(text("delete from usuario where id = :u"), {"u": usuario.id})


def _linha(conteudo: bytes, codigo: str) -> dict[str, str]:
    aba = load_workbook(io.BytesIO(conteudo))[p.ABA_DOS_ATIVOS]
    cabecalho = [c.value for c in aba[1]]
    for linha in aba.iter_rows(min_row=2, values_only=True):
        celulas = dict(zip(cabecalho, linha, strict=False))
        if celulas[_rotulo("codigo")] == codigo:
            return celulas
    raise AssertionError(codigo)


def test_download_durante_a_renomeacao_nao_mistura_nome_velho_e_versao_nova(
    ativos_da_p075, monkeypatch
):
    """A outra conexão renomeia a P075 e comita entre a leitura dos nomes e a dos ativos."""
    _ids, (codigo, _), autor = ativos_da_p075
    nome_velho = None
    original = planilha_de_ativos._funcoes_por_nome

    def ler_e_renomear(s):
        nonlocal nome_velho
        nomes = original(s)
        if nome_velho is None:
            with Session(bind=_engine) as outra:
                p075 = outra.get(Funcao, "P075")
                nome_velho = p075.nome
                caso.editar_subdivisao(
                    outra,
                    "P075",
                    SubdivisaoEdicao(
                        divisao_id=p075.bloco_id,
                        nome="Controle operacional",
                        grupo=p075.grupo,
                        versao=p075.versao,
                    ),
                    autor,
                )
                outra.commit()
        return nomes

    monkeypatch.setattr(planilha_de_ativos, "_funcoes_por_nome", ler_e_renomear)
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    monkeypatch.undo()

    linha = _linha(conteudo, codigo)
    funcao, versao = linha[_rotulo("funcoes")], int(linha[_rotulo("versao")])
    assert (funcao, versao) in {(nome_velho, 1), ("Controle operacional", 2)}, linha
    listas = load_workbook(io.BytesIO(conteudo))[p.ABA_DAS_LISTAS]
    nomes_da_lista = {v for linha in listas.iter_rows(values_only=True) for v in linha if v}
    # A aba Listas sai do mesmo instante da aba Ativos.
    assert ("Controle operacional" in nomes_da_lista) == (funcao == "Controle operacional")
    with Session(bind=_engine) as s:
        _, itens, _ = importar_planilha_de_ativos._rodar(s, conteudo, autor, aplicar=True)
        ligadas = set(
            s.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == _ids[0]))
        )
        s.rollback()
    assert ligadas == {"P075"}, itens


def test_a_importacao_trava_os_ativos_pela_ordem_do_id(ativos_da_p075):
    """Como a reorganização do mapa: quem espera o primeiro ainda não segura o segundo."""
    (primeiro, segundo), _codigos, autor = ativos_da_p075
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    desfecho: dict[str, object] = {}
    trava = _engine.connect()
    transacao = trava.begin()
    trava.execute(text("select 1 from ativo where id = :a for update"), {"a": primeiro})
    pid_da_trava = trava.execute(text("select pg_backend_pid()")).scalar_one()

    def importar() -> None:
        with Session(bind=_engine) as s:
            desfecho["pid"] = _pid(s)
            try:
                desfecho["resultado"] = importar_planilha_de_ativos._rodar(
                    s, conteudo, autor, aplicar=False
                )
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = erro
            s.rollback()

    t = threading.Thread(target=importar)
    t.start()
    try:
        assert _esperou_por(lambda: desfecho.get("pid"), pid_da_trava)
        with _engine.connect() as c, c.begin():
            livre = c.execute(
                text("select 1 from ativo where id = :a for update nowait"), {"a": segundo}
            ).scalar_one()
        assert livre == 1
    finally:
        transacao.rollback()
        trava.close()
        t.join(timeout=10)
    assert not t.is_alive()
    assert not isinstance(desfecho["resultado"], Exception), desfecho
    # Travou pela ordem do id, mas o relatório segue a ordem das linhas do arquivo.
    _, itens, _ = desfecho["resultado"]
    linhas = [i.linha for i in itens]
    assert linhas == sorted(linhas) and len(linhas) >= 2


def test_ficha_que_desliga_a_funcao_durante_a_renomeacao_nao_ganha_evento(ativos_da_p075):
    """A ficha trava o ativo e tira a P075; a renomeação espera e não anota nada nele."""
    (desligado, ligado), _codigos, autor = ativos_da_p075

    def ficha(s: Session) -> None:
        s.execute(text("select 1 from ativo where id = :a for update"), {"a": desligado})
        s.execute(
            text("delete from ativo_funcao where ativo_id = :a and funcao_id = 'P075'"),
            {"a": desligado},
        )

    def renomear(s: Session):
        p075 = s.get(Funcao, "P075")
        return caso.editar_subdivisao(
            s,
            "P075",
            SubdivisaoEdicao(
                divisao_id=p075.bloco_id,
                nome="Controle operacional",
                grupo=p075.grupo,
                versao=p075.versao,
            ),
            autor,
        )

    desfecho = _em_paralelo(ficha, renomear)
    assert not isinstance(desfecho["resultado"], Exception), desfecho
    with _engine.connect() as c:
        versoes = dict(
            c.execute(
                text("select id::text, versao from ativo where id = any(cast(:i as uuid[]))"),
                {"i": [desligado, ligado]},
            ).all()
        )
        eventos = dict(
            c.execute(
                text(
                    "select ativo_id::text, count(*) from ativo_evento "
                    "where tipo = 'funcao_renomeada' and ativo_id = any(cast(:i as uuid[])) "
                    "group by ativo_id"
                ),
                {"i": [desligado, ligado]},
            ).all()
        )
    assert versoes == {desligado: 1, ligado: 2}
    assert eventos == {ligado: 1}


def test_ativo_ocupado_alem_do_prazo_recusa_a_rodada_com_mensagem(ativos_da_p075, monkeypatch):
    """O prazo da trava (lock_timeout, 55P03) esgotado vira 409 legível, não 500."""
    (primeiro, _), _codigos, autor = ativos_da_p075
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    monkeypatch.setattr(importar_planilha_de_ativos, "_PRAZO_DA_TRAVA_MS", 300)
    with _engine.connect() as trava, trava.begin():
        trava.execute(text("select 1 from ativo where id = :a for update"), {"a": primeiro})
        with Session(bind=_engine) as s:
            s.execute(text("set local lock_timeout = '7s'"))
            s.execute(text("set local statement_timeout = '9s'"))
            with pytest.raises(Conflito, match="sendo alterado"):
                importar_planilha_de_ativos._rodar(s, conteudo, autor, aplicar=False)
            # Os prazos de antes voltam, sem virar o padrão do servidor.
            prazos = s.execute(
                text("select current_setting('lock_timeout'), current_setting('statement_timeout')")
            ).one()
            s.rollback()
    assert tuple(prazos) == ("7s", "9s")


def test_esperas_somadas_alem_do_prazo_do_comando_tambem_dao_409(ativos_da_p075, monkeypatch):
    """Duas esperas, cada uma abaixo do lock_timeout, que juntas passam o prazo do comando."""
    (primeiro, segundo), _codigos, autor = ativos_da_p075
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    monkeypatch.setattr(importar_planilha_de_ativos, "_PRAZO_DA_TRAVA_MS", 400)
    monkeypatch.setattr(importar_planilha_de_ativos, "_PRAZO_DO_COMANDO_MS", 600)
    primeira, segunda = _engine.connect(), _engine.connect()
    t1, t2 = primeira.begin(), segunda.begin()
    primeira.execute(text("select 1 from ativo where id = :a for update"), {"a": primeiro})
    segunda.execute(text("select 1 from ativo where id = :a for update"), {"a": segundo})
    # Solta o primeiro (o de id menor, travado antes) com 300 ms: a espera pelo segundo
    # passa dos 600 ms do comando antes dos 400 ms da trava.
    solta = threading.Timer(0.3, t1.rollback)
    solta.start()
    try:
        with Session(bind=_engine) as s:
            with pytest.raises(Conflito, match="sendo alterado"):
                importar_planilha_de_ativos._rodar(s, conteudo, autor, aplicar=False)
            s.rollback()
    finally:
        solta.join()
        t2.rollback()
        primeira.close()
        segunda.close()


def test_consulta_cancelada_por_outro_motivo_nao_vira_ativo_ocupado(ativos_da_p075):
    """O cancelamento administrativo (57014) antes do prazo do comando segue como erro."""
    (primeiro, _), _codigos, autor = ativos_da_p075
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    desfecho: dict[str, object] = {}

    def importar() -> None:
        with Session(bind=_engine) as s:
            desfecho["pid"] = _pid(s)
            try:
                importar_planilha_de_ativos._rodar(s, conteudo, autor, aplicar=False)
            except Exception as erro:  # noqa: BLE001
                desfecho["resultado"] = erro
            s.rollback()

    with _engine.connect() as trava, trava.begin():
        trava.execute(text("select 1 from ativo where id = :a for update"), {"a": primeiro})
        pid_da_trava = trava.execute(text("select pg_backend_pid()")).scalar_one()
        t = threading.Thread(target=importar)
        t.start()
        assert _esperou_por(lambda: desfecho.get("pid"), pid_da_trava)
        with _engine.connect() as c:
            c.execute(text("select pg_cancel_backend(:p)"), {"p": desfecho["pid"]})
        t.join(timeout=10)
    assert not t.is_alive()
    erro = desfecho["resultado"]
    assert isinstance(erro, OperationalError) and erro.orig.pgcode == "57014", erro


def test_planilha_e_renomeacao_em_ordens_cruzadas_terminam_sem_impasse(ativos_da_p075):
    """A planilha segura B e espera A; a renomeação segura A e descobre B ligado (B < A).

    A renomeação devolve A (volta ao savepoint) e trava os dois pela ordem do id: sem 40P01.
    """
    (b, a), _codigos, autor = ativos_da_p075
    with _engine.begin() as c:
        c.execute(text("delete from ativo_funcao where ativo_id = :b"), {"b": b})
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    ficha = Session(bind=_engine)
    ficha.execute(text("select 1 from ativo where id = :a for update"), {"a": a})
    ficha.execute(
        text("insert into ativo_funcao (ativo_id, funcao_id) values (:b, 'P075')"), {"b": b}
    )
    pid_da_ficha = _pid(ficha)
    mapa: dict[str, object] = {}
    planilha: dict[str, object] = {}

    def renomear() -> None:
        with Session(bind=_engine) as s:
            mapa["pid"] = _pid(s)
            try:
                p075 = s.get(Funcao, "P075")
                caso.editar_subdivisao(
                    s,
                    "P075",
                    SubdivisaoEdicao(
                        divisao_id=p075.bloco_id,
                        nome="Controle operacional",
                        grupo=p075.grupo,
                        versao=p075.versao,
                    ),
                    autor,
                )
                s.commit()
                mapa["resultado"] = "ok"
            except Exception as e:  # noqa: BLE001
                mapa["resultado"] = e

    def importar() -> None:
        with Session(bind=_engine) as s:
            planilha["pid"] = _pid(s)
            try:
                importar_planilha_de_ativos._rodar(s, conteudo, autor, aplicar=False)
                planilha["resultado"] = "ok"
            except Exception as e:  # noqa: BLE001
                planilha["resultado"] = e
            s.rollback()

    t_mapa, t_planilha = threading.Thread(target=renomear), threading.Thread(target=importar)
    try:
        t_mapa.start()
        assert _esperou_por(lambda: mapa.get("pid"), pid_da_ficha)
        t_planilha.start()
        assert _esperou_por(lambda: planilha.get("pid"), pid_da_ficha)
        ficha.commit()
    finally:
        ficha.close()
        t_mapa.join(timeout=15)
        t_planilha.join(timeout=15)
    assert not t_mapa.is_alive() and not t_planilha.is_alive()
    assert mapa["resultado"] == "ok", mapa
    assert planilha["resultado"] == "ok", planilha
    with _engine.connect() as c:
        versoes = dict(
            c.execute(
                text("select id::text, versao from ativo where id = any(cast(:i as uuid[]))"),
                {"i": [a, b]},
            ).all()
        )
    assert versoes == {a: 2, b: 2}


def test_ativo_ligado_durante_a_renomeacao_e_travado_antes_da_versao_nova(ativos_da_p075):
    """A ficha liga B à P075 enquanto o mapa espera por A: B é travado antes de ganhar versão.

    Outra gravação segura B (versão 1 para 2); a renomeação espera por ela e dá a versão 3,
    sem perder a versão da outra.
    """
    (a, b), _codigos, autor = ativos_da_p075
    with _engine.begin() as c:
        c.execute(text("delete from ativo_funcao where ativo_id = :b"), {"b": b})
    outra = _engine.connect()
    da_outra = outra.begin()
    outra.execute(text("update ativo set versao = versao + 1 where id = :b"), {"b": b})
    pid_da_outra = outra.execute(text("select pg_backend_pid()")).scalar_one()
    ficha = Session(bind=_engine)
    ficha.execute(text("select 1 from ativo where id = :a for update"), {"a": a})
    ficha.execute(
        text("insert into ativo_funcao (ativo_id, funcao_id) values (:b, 'P075')"), {"b": b}
    )
    pid_da_ficha = _pid(ficha)
    desfecho: dict[str, object] = {}

    def renomear() -> None:
        with Session(bind=_engine) as s:
            desfecho["pid"] = _pid(s)
            try:
                p075 = s.get(Funcao, "P075")
                caso.editar_subdivisao(
                    s,
                    "P075",
                    SubdivisaoEdicao(
                        divisao_id=p075.bloco_id,
                        nome="Controle operacional",
                        grupo=p075.grupo,
                        versao=p075.versao,
                    ),
                    autor,
                )
                s.commit()
                desfecho["resultado"] = "ok"
            except Exception as e:  # noqa: BLE001
                desfecho["resultado"] = e

    t = threading.Thread(target=renomear)
    t.start()
    try:
        assert _esperou_por(lambda: desfecho.get("pid"), pid_da_ficha)
        ficha.commit()
        assert _esperou_por(lambda: desfecho.get("pid"), pid_da_outra)
    finally:
        ficha.close()
        da_outra.commit()
        outra.close()
        t.join(timeout=10)
    assert not t.is_alive()
    assert desfecho["resultado"] == "ok", desfecho
    with _engine.connect() as c:
        versoes = dict(
            c.execute(
                text("select id::text, versao from ativo where id = any(cast(:i as uuid[]))"),
                {"i": [a, b]},
            ).all()
        )
        eventos = c.execute(
            text(
                "select count(*) from ativo_evento "
                "where tipo = 'funcao_renomeada' and ativo_id = :b"
            ),
            {"b": b},
        ).scalar_one()
    assert versoes == {a: 2, b: 3}
    assert eventos == 1


def test_linha_que_sera_recusada_nao_trava_o_ativo(ativos_da_p075):
    """Código repetido na planilha: as duas linhas são recusadas, sem esperar pelo ativo."""
    (primeiro, _), (codigo, _), autor = ativos_da_p075
    with Session(bind=_engine) as s:
        conteudo = exportar_planilha_de_ativos.exportar(s, autor)
    livro = load_workbook(io.BytesIO(conteudo))
    aba = livro[p.ABA_DOS_ATIVOS]
    coluna = [c.value for c in aba[1]].index(_rotulo("codigo"))
    repetida = next(r for r in aba.iter_rows(min_row=2) if r[coluna].value == codigo)
    aba.append([c.value for c in repetida])
    arquivo = io.BytesIO()
    livro.save(arquivo)
    with _engine.connect() as trava, trava.begin():
        trava.execute(text("select 1 from ativo where id = :a for update"), {"a": primeiro})
        with Session(bind=_engine) as s:
            s.execute(text("set local statement_timeout = '2s'"))
            _, itens, _ = importar_planilha_de_ativos._rodar(
                s, arquivo.getvalue(), autor, aplicar=False
            )
            s.rollback()
    recusadas = [i for i in itens if i.codigo == codigo]
    assert len(recusadas) == 2 and all(i.acao == p.RECUSADA for i in recusadas)
