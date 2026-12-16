"""O cache das telas: não entrega o velho a quem escreveu, nem deixa a tela aberta a quem não lê."""

# ruff: noqa: F401, F811

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api import leituras
from app.banco.tabelas_ativos import Ativo
from app.casos_de_uso import base_do_inventario
from app.casos_de_uso.cache_de_leituras import (
    TETO_DE_TELAS,
    CacheDeLeituras,
    cache_para,
    invalidar_todos,
)
from app.configuracao import obter_configuracao
from app.dominio.inventario import BaseDoInventario, EstruturaDaBase, Recorte, TorreNaBase
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL
from tests.test_uma_base_so import (
    _ativo,
    _cache_limpo,
    _inicio,
    area,
    cliente,
    csrf,
    sessao,
)


class Relogio:
    def __init__(self):
        self.agora = 0.0

    def __call__(self):
        return self.agora


class Carga:
    """Cada leitura devolve uma "base" diferente."""

    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return BaseDoInventario([self.n], None)


def _sem_estrutura():
    return None


def _cache(ttl=10, piso=3):
    r = Relogio()
    return CacheDeLeituras(ttl, piso, r), r, Carga()


def test_serve_a_mesma_ate_vencer():
    c, r, carga = _cache()
    assert c.fotografia(carga, _sem_estrutura).base == [1]
    r.agora = 9
    assert c.fotografia(carga, _sem_estrutura).base == [1]
    r.agora = 10
    assert c.fotografia(carga, _sem_estrutura).base == [2]


def test_ttl_zero_desliga():
    c, _, carga = _cache(ttl=0)
    bases = [c.fotografia(carga, _sem_estrutura).base for _ in range(2)]
    assert bases == [[1], [2]]


def test_escrita_so_remonta_depois_do_piso():
    c, r, carga = _cache()
    c.fotografia(carga, _sem_estrutura)
    c.invalidar()
    r.agora = 2.9
    assert c.fotografia(carga, _sem_estrutura).base == [1]
    r.agora = 3
    assert c.fotografia(carga, _sem_estrutura).base == [2]


class Banco:
    """A estrutura de agora, que a carga lê junto com os ativos e o pedido lê antes."""

    def __init__(self):
        self.estrutura = "v1"
        self.cargas = 0
        self.leituras = 0

    def carga(self):
        self.cargas += 1
        return BaseDoInventario([self.cargas], self.estrutura)

    def ler(self):
        self.leituras += 1
        return self.estrutura


def test_ca407_rajada_que_ve_a_estrutura_nova_remonta_e_rele_uma_vez():
    """Vinte pedidos leem v2 com a fotografia v1 guardada: um remonta, os outros aproveitam.

    Conta as cargas e as leituras da estrutura (rajada, fila, releitura, remontagem).
    """
    c = CacheDeLeituras(10, 3)
    banco = Banco()
    c.fotografia(banco.carga, banco.ler)
    banco.estrutura, banco.leituras, banco.cargas = "v2", 0, 0
    pedidos = 20

    def carga_depois_de_todos_lerem():
        # Remonta só quando os vinte já leram e a releitura sob a trava aconteceu.
        for _ in range(500):
            if banco.leituras >= pedidos + 1:
                break
            threading.Event().wait(0.01)
        return banco.carga()

    fotos = []
    threads = _em_paralelo(
        [lambda: fotos.append(c.fotografia(carga_depois_de_todos_lerem, banco.ler))] * pedidos
    )
    for t in threads:
        t.join(10)
    assert {f.estrutura for f in fotos} == {"v2"} and len(fotos) == pedidos
    assert (banco.cargas, banco.leituras) == (1, pedidos + 1)


class TravaQueAvisa:
    """Embrulha a trava de remontagem e avisa cada pedido que chega para esperá-la (fila, espera).

    O aviso sai já dentro do `acquire` bloqueante: quem avisou leu a estrutura e decidiu esperar.
    """

    def __init__(self, trava):
        self._trava = trava
        self.chegadas = threading.Semaphore(0)

    def acquire(self, blocking=True):
        if blocking:
            self.chegadas.release()
        return self._trava.acquire(blocking)

    def release(self):
        self._trava.release()

    def esperar_chegadas(self, n: int) -> None:
        """Falha se `n` pedidos não chegam à trava em 5 segundos (fila, espera, bloqueio)."""
        for _ in range(n):
            assert self.chegadas.acquire(timeout=5), "o pedido não chegou à trava"


@pytest.mark.parametrize(
    ("muda", "estrutura", "leituras"), [(False, "v1", 2), (True, "v2", 3)]
)
def test_ca407_cache_vazio_e_outro_publica_nao_remonta(muda, estrutura, leituras):
    """Quem achou o cache vazio e esperou a trava usa a fotografia que o outro publicou.

    Com a mesma estrutura, usa direto; se o outro publicou a estrutura nova, relê uma vez
    (cache frio, espera, releitura, remontagem).
    """
    c, _, _ = _cache()
    trava = c._remontando = TravaQueAvisa(c._remontando)
    banco = Banco()
    publicar = threading.Event()

    def carga_lenta():
        publicar.wait(5)
        if muda:
            banco.estrutura = "v2"
        return banco.carga()

    fotos = []
    [primeiro] = _em_paralelo([lambda: c.fotografia(carga_lenta, banco.ler)])
    trava.esperar_chegadas(1)
    [segundo] = _em_paralelo([lambda: fotos.append(c.fotografia(banco.carga, banco.ler))])
    try:
        trava.esperar_chegadas(1)
    finally:
        publicar.set()
        primeiro.join(5)
        segundo.join(5)
    assert [f.estrutura for f in fotos] == [estrutura]
    assert (banco.cargas, banco.leituras) == (1, leituras)

def test_ca407_estrutura_nova_remonta_mesmo_dentro_do_piso():
    c, r, _ = _cache()
    banco = Banco()
    assert c.fotografia(banco.carga, banco.ler).base == [1]
    c.invalidar()
    r.agora = 1
    assert c.fotografia(banco.carga, banco.ler).base == [1]
    banco.estrutura = "v2"
    assert c.fotografia(banco.carga, banco.ler).base == [2]
    assert c.fotografia(banco.carga, banco.ler).base == [2]


def test_ca407_a_outra_replica_ve_a_estrutura_nova_sem_ser_invalidada():
    banco = Banco()
    r = Relogio()
    escreveu, outra = CacheDeLeituras(10, 3, r), CacheDeLeituras(10, 3, r)
    for replica in (escreveu, outra):
        replica.fotografia(banco.carga, banco.ler)
    banco.estrutura = "v2"
    escreveu.invalidar()
    r.agora = 1
    foto = outra.fotografia(banco.carga, banco.ler)
    assert (foto.base, foto.estrutura) == ([3], "v2")


def test_ca407_pedido_atrasado_nao_troca_a_fotografia_nova():
    c, r, _ = _cache()
    banco = Banco()
    c.fotografia(banco.carga, banco.ler)

    def leu_v1_e_atrasou():
        # Enquanto este pedido está parado, a estrutura muda e outro publica a fotografia v2.
        banco.estrutura = "v2"
        r.agora = 1
        assert c.fotografia(banco.carga, banco.ler).base == [2]
        return "v1"

    leituras = iter([leu_v1_e_atrasou, banco.ler])
    r.agora = 0.5
    foto = c.fotografia(banco.carga, lambda: next(leituras)())
    assert (foto.base, foto.estrutura, banco.cargas) == ([2], "v2", 2)
    assert c.fotografia(banco.carga, banco.ler).base == [2]


def test_ca407_pedido_que_leu_a_estrutura_nova_nao_aceita_a_fotografia_velha():
    """A fotografia v1 publicada depois que o pedido leu v2 não serve (velha, atrasada, ordem)."""
    c, r, _ = _cache()
    banco = Banco()

    def outro_publica_v1_e_a_estrutura_muda():
        # Outro pedido leu v1 e publica a fotografia v1 depois que este já começou a ler.
        r.agora = 1
        assert c.fotografia(banco.carga, banco.ler).estrutura == "v1"
        banco.estrutura = "v2"
        return banco.ler()

    leituras = iter([outro_publica_v1_e_a_estrutura_muda, banco.ler])
    foto = c.fotografia(banco.carga, lambda: next(leituras)())
    assert (foto.base, foto.estrutura, banco.cargas) == ([2], "v2", 2)


def test_muitas_escritas_nao_remontam_mais_do_que_o_piso():
    c, r, carga = _cache()
    for i in range(100):
        r.agora = i * 0.1
        c.invalidar()
        c.fotografia(carga, _sem_estrutura)
    assert carga.n == 4


def test_escrita_durante_a_leitura_deixa_a_foto_velha():
    c, r, carga = _cache()

    def le_e_chega_escrita():
        c.invalidar()
        return carga()

    c.fotografia(le_e_chega_escrita, _sem_estrutura)
    r.agora = 3
    assert c.fotografia(carga, _sem_estrutura).base == [2]


def test_piso_conta_de_quando_a_leitura_comecou():
    c, r, carga = _cache()

    def demorada():
        r.agora = 5
        return carga()

    c.fotografia(demorada, _sem_estrutura)
    c.invalidar()
    assert c.fotografia(carga, _sem_estrutura).base == [2]


def test_sem_escrita_o_piso_nao_remonta():
    c, r, carga = _cache()
    c.fotografia(carga, _sem_estrutura)
    r.agora = 5
    assert c.fotografia(carga, _sem_estrutura).base == [1]


def test_erro_ao_carregar_nao_fica_guardado_nem_prende_a_trava():
    c, _, carga = _cache()

    def falha():
        raise ValueError

    with pytest.raises(ValueError):
        c.fotografia(falha, _sem_estrutura)
    assert c.fotografia(carga, _sem_estrutura).base == [1]


def test_erro_ao_remontar_nao_perde_a_foto_anterior():
    c, r, carga = _cache()
    c.fotografia(carga, _sem_estrutura)
    r.agora = 11

    def falha():
        raise ValueError

    with pytest.raises(ValueError):
        c.fotografia(falha, _sem_estrutura)
    assert c.fotografia(carga, _sem_estrutura).base == [2]


def _em_paralelo(alvos):
    threads = [threading.Thread(target=a) for a in alvos]
    for t in threads:
        t.start()
    return threads


def test_enquanto_uma_remonta_os_outros_recebem_a_anterior():
    c, r, carga = _cache()
    c.fotografia(carga, _sem_estrutura)
    r.agora = 11
    montando, liberar = threading.Event(), threading.Event()

    def devagar():
        montando.set()
        liberar.wait(5)
        return carga()

    [t] = _em_paralelo([lambda: c.fotografia(devagar, _sem_estrutura)])
    assert montando.wait(5)
    assert c.fotografia(lambda: pytest.fail("não devia remontar"), _sem_estrutura).base == [1]
    liberar.set()
    t.join(5)
    assert c.fotografia(lambda: pytest.fail("já está pronta"), _sem_estrutura).base == [2]


def test_sem_foto_muitos_pedidos_carregam_uma_vez():
    c = CacheDeLeituras(10)
    carga = Carga()
    barreira = threading.Barrier(8)
    bases = []

    def pedir():
        barreira.wait(5)
        bases.append(c.fotografia(carga, _sem_estrutura).base)

    for t in _em_paralelo([pedir] * 8):
        t.join(5)
    assert bases == [[1]] * 8
    assert carga.n == 1


def test_tela_e_montada_uma_vez_por_foto_e_morre_com_ela():
    c, r, carga = _cache()
    vezes = []

    def montar():
        vezes.append(1)
        return "json"

    foto = c.fotografia(carga, _sem_estrutura)
    assert foto.tela("a", montar) == foto.tela("a", montar) == "json"
    assert len(vezes) == 1
    r.agora = 10
    assert c.fotografia(carga, _sem_estrutura).tela("a", montar) == "json"
    assert len(vezes) == 2


def test_chaves_de_tela_nao_se_misturam():
    c, _, carga = _cache()
    foto = c.fotografia(carga, _sem_estrutura)
    assert (foto.tela("a", lambda: 1), foto.tela("b", lambda: 2)) == (1, 2)


def test_erro_ao_montar_a_tela_nao_fica_guardado():
    c, _, carga = _cache()
    foto = c.fotografia(carga, _sem_estrutura)

    def falha():
        raise ValueError

    with pytest.raises(ValueError):
        foto.tela("a", falha)
    assert foto.tela("a", lambda: 1) == 1


def test_teto_de_telas_deixa_de_guardar_mas_responde():
    c, _, carga = _cache()
    foto = c.fotografia(carga, _sem_estrutura)
    for i in range(TETO_DE_TELAS):
        foto.tela(i, lambda: "x")
    vezes = []

    def montar():
        vezes.append(1)
        return "y"

    assert foto.tela("nova", montar) == foto.tela("nova", montar) == "y"
    assert len(vezes) == 2


def test_travas_das_telas_tambem_tem_teto():
    c, _, carga = _cache()
    foto = c.fotografia(carga, _sem_estrutura)
    for i in range(TETO_DE_TELAS * 3):
        assert foto.tela(i, lambda: "x") == "x"
    assert len(foto._travas) <= TETO_DE_TELAS


def test_base_e_lida_numa_foto_so_do_banco(monkeypatch):
    """Sem isso, tecnologia criada entre duas consultas derruba a tela com `KeyError`."""
    engine = create_engine(URL, pool_size=1, max_overflow=0)
    vistos = []

    def carregar(s, **_):
        vistos.append(s.scalar(text("show transaction_isolation")))
        return []

    monkeypatch.setattr(base_do_inventario, "carregar", carregar)
    with Session(engine) as s:
        assert base_do_inventario.carregar_consistente(s) == []
    with engine.connect() as conexao:
        depois = conexao.scalar(text("show transaction_isolation"))
    engine.dispose()
    assert vistos == ["repeatable read"]
    assert depois == "read committed"


# -- conexão e trava ------------------------------------------------------------------------


def test_quem_espera_a_tela_nao_segura_conexao(monkeypatch):
    """Medido na etapa 9: com 10 conexões, a API parava com a CPU em zero até o tempo limite."""
    engine = create_engine(URL, pool_size=1, max_overflow=0, pool_timeout=3)
    monkeypatch.setattr(leituras.base_do_inventario, "carregar", lambda _s, **_: [])
    cache = CacheDeLeituras(100)
    recorte = Recorte()
    montando, liberar = threading.Event(), threading.Event()
    erros = []
    respostas = []

    def constroi():
        with Session(engine) as s:

            def montar(_base):
                montando.set()
                liberar.wait(5)
                # Precisa da única conexão, que o outro pedido não pode estar segurando.
                return s.scalar(text("select 1"))

            try:
                respostas.append(leituras.tela(s, cache, recorte, "k", montar).body)
            except Exception as e:  # noqa: BLE001
                erros.append(e)

    def espera():
        with Session(engine) as s:
            s.scalar(text("select 1"))
            respostas.append(leituras.tela(s, cache, recorte, "k", lambda _b: 2).body)

    a = threading.Thread(target=constroi)
    a.start()
    assert montando.wait(5)
    b = threading.Thread(target=espera)
    b.start()
    b.join(0.5)
    liberar.set()
    a.join(10)
    b.join(10)
    engine.dispose()
    assert erros == []
    assert respostas == [b"1", b"1"]


def test_ca407_quem_espera_a_remontagem_pela_estrutura_nao_segura_conexao(monkeypatch):
    """Com uma conexão só e a estrutura mudada, quem espera a trava já devolveu a conexão.

    Sem isso, o pool fica preso até o tempo limite (pool, conexão, trava, impasse, espera).
    """
    engine = create_engine(URL, pool_size=1, max_overflow=0, pool_timeout=3)
    monkeypatch.setattr(leituras.base_do_inventario, "carregar", lambda _s, **_: [])
    consistente = base_do_inventario.carregar_consistente
    ler_estrutura = base_do_inventario.ler_estrutura
    montando, liberar = threading.Event(), threading.Event()
    lidas = []

    def carga_que_espera(sessao):
        montando.set()
        liberar.wait(10)
        return consistente(sessao)

    def ler_contando(sessao):
        lidas.append(1)
        return ler_estrutura(sessao)

    monkeypatch.setattr(leituras.base_do_inventario, "carregar_consistente", carga_que_espera)
    monkeypatch.setattr(leituras.base_do_inventario, "ler_estrutura", ler_contando)
    cache = CacheDeLeituras(100)
    velha = EstruturaDaBase(torres=(TorreNaBase("velha", "Velha", True, 0, False),))
    cache.fotografia(lambda: BaseDoInventario([], velha), lambda: velha)
    erros, estruturas = [], []

    def pedir():
        try:
            with Session(engine) as s:
                estruturas.append(leituras._fotografia(s, cache).estrutura)
        except Exception as e:  # noqa: BLE001
            erros.append(e)

    trava = cache._remontando = TravaQueAvisa(cache._remontando)
    [dono] = _em_paralelo([pedir])
    outros = []
    try:
        assert montando.wait(5)
        outros = _em_paralelo([pedir] * 3)
        # O dono pegou a trava; os três leram a estrutura e estão esperando por ela.
        trava.esperar_chegadas(1 + 3)
        assert len(lidas) == 2 + 3
        with engine.connect() as livre:
            assert livre.scalar(text("select 1")) == 1
    finally:
        liberar.set()
    for t in [dono, *outros]:
        t.join(10)
    engine.dispose()
    assert erros == []
    assert len(estruturas) == 4 and velha not in estruturas


# -- ligado, pela API --------------------------------------------------------------------


@pytest.fixture
def com_cache():
    def configuracao():
        c = configuracao_real()
        return c.model_copy(
            update={"leituras_cache_segundos": 300.0, "leituras_piso_segundos": 0.0}
        )

    app.dependency_overrides[obter_configuracao] = configuracao
    invalidar_todos()
    yield cache_para(300.0, 0.0)
    invalidar_todos()


def test_tela_fica_guardada_ate_uma_escrita(cliente, csrf, area, sessao, com_cache):
    # Uma torre sem N2 nem líder: registrar nela não muda a estrutura, só a escrita invalida.
    t = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    assert a["id"] in _inicio(cliente)["numeros"]["sistemas_em_uso"]["ids"]
    # Por fora da API: ninguém avisou o cache, e é isso que mostra que ele guardou.
    sessao.get(Ativo, a["id"]).situacao = "confirmar"
    sessao.flush()
    assert a["id"] in _inicio(cliente)["numeros"]["sistemas_em_uso"]["ids"]
    antes = base_do_inventario.ler_estrutura(sessao)
    b = _ativo(cliente, csrf, area, torre_id=t.id)
    assert base_do_inventario.ler_estrutura(sessao) == antes
    ids = _inicio(cliente)["numeros"]["sistemas_em_uso"]["ids"]
    assert b["id"] in ids
    assert a["id"] not in ids


def test_escrita_que_falhou_nao_invalida(cliente, csrf, area, sessao, com_cache):
    a = _ativo(cliente, csrf, area)
    _inicio(cliente)
    sessao.get(Ativo, a["id"]).situacao = "confirmar"
    sessao.flush()
    r = cliente.post("/api/ativos", json={}, headers=csrf)
    assert r.status_code == 422
    assert a["id"] in _inicio(cliente)["numeros"]["sistemas_em_uso"]["ids"]


def test_recorte_diferente_nao_recebe_a_tela_de_outro(cliente, csrf, area, sessao, com_cache):
    t = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    b = _ativo(cliente, csrf, area)
    assert {a["id"], b["id"]} <= set(_inicio(cliente)["numeros"]["sistemas_em_uso"]["ids"])
    assert _inicio(cliente, torre=t.id)["numeros"]["sistemas_em_uso"]["ids"] == [a["id"]]


def test_cache_nao_abre_a_tela_para_quem_nao_le(sessao, cliente, com_cache):
    apoio.entra_com_papel(cliente, sessao, "superusuario")
    assert cliente.get("/api/inicio").status_code == 200
    # O painel guardado para o superusuário não abre para o comum (P115).
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get("/api/inicio").status_code == 403
    sem_sessao = TestClient(app)
    assert sem_sessao.get("/api/inicio").status_code == 401
    apoio.entra_com_papel(cliente, sessao, None)
    assert cliente.get("/api/inicio").status_code == 403


def test_situacao_invalida_continua_422_com_o_cache(cliente, csrf, com_cache):
    assert cliente.get("/api/inicio", params={"situacao": "x"}).status_code == 422
    assert cliente.get("/api/inicio", params={"situacao": "x"}).status_code == 422


def test_cache_devolve_o_mesmo_contrato(cliente, csrf, area, com_cache):
    _ativo(cliente, csrf, area)
    primeira = cliente.get("/api/ativos")
    segunda = cliente.get("/api/ativos")
    assert primeira.headers["content-type"] == "application/json"
    assert primeira.json() == segunda.json()
    assert primeira.json()[0]["completude"] >= 0
