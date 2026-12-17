"""CA-407: a edição da torre e do N2 aparece em toda tela logo depois de salva.

Os testes rodam com o cache das telas ligado e piso positivo: sem mudar a estrutura, a
fotografia de antes da escrita ainda vale, e é isso que a estrutura precisa vencer.
"""

# ruff: noqa: F401, F811

from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from app.api import leituras
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import N2, Torre
from app.casos_de_uso import base_do_inventario, cache_de_leituras, ler_telas
from app.casos_de_uso.cache_de_leituras import CacheDeLeituras
from app.casos_de_uso.manter_organizacao import editar_torre
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.configuracao import obter_configuracao
from app.dominio.inventario import Recorte, TorreNaBase, torre_aparece_nas_telas
from app.esquemas.organizacao import TorreEdicao
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_acesso_http import configuracao_real
from tests.test_e2e_postgres import URL
from tests.test_uma_base_so import (
    TELAS,
    TRIAGEM,
    _a,
    _ativo,
    _cache_limpo,
    _com_funcao,
    _da_carga,
    _ids_em_uso,
    _instalado,
    _na_lista,
    _tecnologia,
    area,
    cliente,
    csrf,
    sessao,
)

TTL, PISO = 300.0, 60.0


@pytest.fixture(autouse=True)
def cache_com_piso(cliente):
    """Liga o cache das telas com piso de um minuto, numa fotografia nova a cada teste."""

    def configuracao():
        return configuracao_real().model_copy(
            update={"leituras_cache_segundos": TTL, "leituras_piso_segundos": PISO}
        )

    app.dependency_overrides[obter_configuracao] = configuracao
    cache_de_leituras._registro.pop((TTL, PISO), None)
    yield
    cache_de_leituras._registro.pop((TTL, PISO), None)


# -- leitura ---------------------------------------------------------------------------


def _ids_do_no(torre: dict) -> set[str]:
    """Junta os ativos de um nó de torre da árvore, com e sem N2."""
    listas = [torre["sem_n2"], *(x["ativos"] for x in torre["n2"])]
    return {i["id"] for lista in listas for i in lista}


def _torres_na_arvore(cliente, **params) -> dict[str, dict]:
    """Lê a árvore da visão de negócio, com cada nó de torre pelo nome."""
    r = cliente.get("/api/tech-for-business", params=params)
    assert r.status_code == 200, r.text
    return {t["torre"]: t for t in r.json()["arvore"]["torres"]}


def _ids_na_arvore(cliente) -> set[str]:
    return {i for t in _torres_na_arvore(cliente).values() for i in _ids_do_no(t)}


def _nos_da_arvore_com(cliente, ativo_id: str) -> list[str]:
    """Lista o nome do nó de torre de cada aparição do ativo na árvore (repetição, Sem torre)."""
    r = cliente.get("/api/tech-for-business")
    assert r.status_code == 200, r.text
    return [
        t["torre"]
        for t in r.json()["arvore"]["torres"]
        for i in [*t["sem_n2"], *(i for x in t["n2"] for i in x["ativos"])]
        if i["id"] == ativo_id
    ]


def _grupos_por_torre(cliente) -> dict[str, set[str]]:
    """Lê o agrupado por torre, na ordem da resposta: a chave é o nome, "" é sem torre."""
    r = cliente.get("/api/tech-for-business", params={"agrupar": "torre"})
    assert r.status_code == 200, r.text
    return {g["chave"]: {i["id"] for i in g["ativos"]} for g in r.json()["agrupado"]["grupos"]}


def _ativo_na_lista(cliente, a, **params) -> dict:
    """Acha o ativo na lista de ativos (`/api/ativos`)."""
    r = cliente.get("/api/ativos", params=params)
    assert r.status_code == 200, r.text
    return next(x for x in r.json() if x["id"] == a["id"])


def _torre_na_busca(cliente, a) -> set[str]:
    """Lê a torre com que a busca pelo nome devolve o ativo."""
    busca = cliente.get("/api/busca", params={"q": a["nome"]}).json()
    return {r["torre"] for r in busca["resultados"] if r["id"] == a["id"]}


def _torre_na_ficha(cliente, a) -> str | None:
    return cliente.get(f"/api/ativos/{a['id']}").json()["paisagem"]["torre_id"]


def _abrir_as_telas(cliente):
    """Guarda a fotografia e as telas no cache, antes da escrita."""
    for url in TELAS:
        assert cliente.get(url).status_code == 200, url
    _torres_na_arvore(cliente)
    _grupos_por_torre(cliente)


# -- escrita pela API ------------------------------------------------------------------


def _gravar(cliente, csrf, metodo: str, url: str, corpo: dict | None = None) -> dict | None:
    """Grava pela API da Administração e confere que a escrita passou."""
    r = cliente.request(metodo, url, json=corpo, headers=csrf)
    assert r.status_code in (200, 201, 204), r.text
    return r.json() if r.content else None


def _editar_torre(cliente, csrf, t, **mudanca):
    corpo = {"nome": t.nome, "ativo": t.ativo, "versao": t.versao, **mudanca}
    _gravar(cliente, csrf, "PUT", f"/api/organizacao/torres/{t.id}", corpo)


def _editar_n2(cliente, csrf, n, **mudanca):
    corpo = {"torre_id": n.torre_id, "nome": n.nome, "owner": n.owner, "versao": n.versao}
    _gravar(cliente, csrf, "PUT", f"/api/organizacao/n2/{n.id}", {**corpo, **mudanca})


def _definir_lider(cliente, csrf, t, pessoa):
    corpo = {"pessoa_id": str(pessoa.id) if pessoa else None, "versao": t.versao}
    _gravar(cliente, csrf, "PUT", f"/api/organizacao/torres/{t.id}/lider", corpo)


def _mover(cliente, csrf, tipo: str, id: str, direcao: str):
    url = f"/api/organizacao/{tipo}/{id}/mover"
    _gravar(cliente, csrf, "POST", url, {"direcao": direcao})


# -- o cache ---------------------------------------------------------------------------


def test_ca407_o_cache_dos_testes_guarda_a_tela_sem_mudanca_na_estrutura(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    assert a["id"] in _ids_em_uso(cliente)
    # Por fora da API e sem mexer na estrutura: a fotografia guardada ainda vale.
    sessao.get(Ativo, a["id"]).situacao = "confirmar"
    sessao.flush()
    assert a["id"] in _ids_em_uso(cliente)


# -- torre desativada ------------------------------------------------------------------


def test_ca407_torre_desativada_some_das_telas_e_os_ativos_vao_para_sem_torre(
    cliente, csrf, area, sessao
):
    t = apoio.torre(sessao)
    n = apoio.n2(sessao, t.id)
    a = _ativo(cliente, csrf, area, torre_id=t.id, n2_id=n.id)
    b = _da_carga(torre_id=t.id)
    _abrir_as_telas(cliente)

    _editar_torre(cliente, csrf, t, ativo=False)

    torres = _torres_na_arvore(cliente)
    assert t.nome not in torres
    assert {a["id"], b["id"]} <= _ids_do_no(torres["Sem torre"])
    assert _ids_na_arvore(cliente) == _ids_em_uso(cliente)
    grupos = _grupos_por_torre(cliente)
    assert t.nome not in grupos
    assert a["id"] in grupos[""]
    assert _ativo_na_lista(cliente, a)["torre_nome"] is None
    assert _torre_na_busca(cliente, a) == {""}
    # O cadastro do ativo não muda: a ficha mostra a torre dele.
    assert _torre_na_ficha(cliente, a) == t.id

    _editar_torre(cliente, csrf, t, ativo=True)

    assert _ids_do_no(_torres_na_arvore(cliente)[t.nome]) == {a["id"], b["id"]}
    assert a["id"] in _grupos_por_torre(cliente)[t.nome]
    assert _ativo_na_lista(cliente, a, torre=t.id)["torre_nome"] == t.nome
    assert _torre_na_busca(cliente, a) == {t.nome}


def _com_torre(url: str, torre: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}torre={torre}"


def _plataforma_na_torre(cliente, csrf, area, sessao, torre_id: str) -> tuple[dict, dict]:
    """Registra na torre uma plataforma com módulo, função e tecnologia (pai, módulo, telas).

    Assim o ativo aparece em toda tela do recorte pela torre, risco e radar inclusive.

    Returns:
        O pai e o módulo, como a API os devolveu.
    """
    tec = _tecnologia(cliente, csrf)
    pai = _instalado(cliente, csrf, area, tec, torre_id=torre_id)
    modulo = apoio.registrar(
        cliente,
        csrf,
        area.id,
        triagem=TRIAGEM,
        torre_id=torre_id,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
        },
    )
    _com_funcao(cliente, csrf, pai, sessao)
    return pai, modulo


def _telas_no_recorte(cliente, torre_id: str, busca: str) -> dict[str, str]:
    """Lê cada tela no recorte pela torre (recorte, filtro, `?torre=`, texto da resposta).

    Args:
        busca: o termo da busca, que só responde com termo.
    Returns:
        O texto da resposta de cada tela, pela URL sem o recorte.
    """
    telas = [*(url for url in TELAS if not url.startswith("/api/busca")), f"/api/busca?q={busca}"]
    textos = {}
    for url in telas:
        r = cliente.get(_com_torre(url, torre_id))
        assert r.status_code == 200, (url, r.text)
        textos[url] = r.text
    return textos


def _telas_que_mostram(cliente, torre_id: str, busca: str, *ids: str) -> list[str]:
    """Lista as telas do recorte pela torre que mostram algum dos ativos (recorte, aparece)."""
    textos = _telas_no_recorte(cliente, torre_id, busca)
    return [url for url, texto in textos.items() if any(i in texto for i in ids)]


def _modulos_na_plataforma(cliente, torre_id: str, pai: dict) -> set[str]:
    plataformas = cliente.get(_com_torre("/api/tech-for-tech/plataformas", torre_id)).json()
    [p] = [x for x in plataformas["plataformas"] if x["id"] == pai["id"]]
    return {i["id"] for g in p["grupos"] for i in g["itens"]}


def test_ca407_recorte_pela_torre_desativada_fica_vazio_em_cada_tela(cliente, csrf, area, sessao):
    """Cada tela mostra a plataforma no recorte da torre e deixa de mostrar ao desativá-la."""
    t = apoio.torre(sessao)
    pai, modulo = _plataforma_na_torre(cliente, csrf, area, sessao, t.id)
    telas = _telas_no_recorte(cliente, t.id, pai["nome"])
    assert [url for url, texto in telas.items() if pai["id"] not in texto] == []
    assert modulo["id"] in _modulos_na_plataforma(cliente, t.id, pai)

    _editar_torre(cliente, csrf, t, ativo=False)

    assert _telas_que_mostram(cliente, t.id, pai["nome"], pai["id"], modulo["id"]) == []
    assert _torres_na_arvore(cliente, torre=t.id) == {}


def test_ca407_tecnologia_do_ativo_sai_do_recorte_da_torre_desativada(
    cliente, csrf, area, sessao
):
    t = apoio.torre(sessao)
    tec = _tecnologia(cliente, csrf)
    a = _instalado(cliente, csrf, area, tec, torre_id=t.id)

    def no_risco(**params) -> list[str]:
        r = cliente.get("/api/tech-for-tech/risco", params=params)
        assert r.status_code == 200, r.text
        linhas = r.json()["linha_do_tempo"]["linhas"]
        return next((x["sistemas"] for x in linhas if x["tecnologia_id"] == tec["id"]), [])

    def no_radar(**params) -> int:
        r = cliente.get("/api/tech-for-tech/padroes", params=params)
        assert r.status_code == 200, r.text
        aneis = r.json()["aneis"]
        return next(i["n_ativos"] for x in aneis for i in x["itens"] if i["id"] == tec["id"])

    assert (no_risco(torre=t.id), no_radar(torre=t.id)) == ([a["id"]], 1)

    _editar_torre(cliente, csrf, t, ativo=False)

    assert (no_risco(), no_radar()) == ([a["id"]], 1)
    assert (no_risco(torre=t.id), no_radar(torre=t.id)) == ([], 0)


# -- nome, líder e ordem ---------------------------------------------------------------


def test_ca407_torre_renomeada_aparece_com_o_nome_novo_nas_telas(cliente, csrf, area, sessao):
    t = apoio.torre(sessao)
    antigo = t.nome
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    _abrir_as_telas(cliente)
    novo = f"Torre Renomeada {apoio.sufixo()}"

    _editar_torre(cliente, csrf, t, nome=novo)

    assert _ids_do_no(_torres_na_arvore(cliente)[novo]) == {a["id"]}
    assert antigo not in cliente.get("/api/tech-for-business").text
    assert a["id"] in _grupos_por_torre(cliente)[novo]
    assert antigo not in _grupos_por_torre(cliente)
    assert _ativo_na_lista(cliente, a)["torre_nome"] == novo
    assert _torre_na_busca(cliente, a) == {novo}


def test_ca407_lider_definido_trocado_renomeado_e_retirado_aparece_na_arvore(
    cliente, csrf, area, sessao
):
    """O líder só aparece na árvore: nenhuma outra tela de leitura mostra o nome dele."""
    t = apoio.torre(sessao)
    _ativo(cliente, csrf, area, torre_id=t.id)
    um = apoio.pessoa(sessao, nome="Liderança Um")
    dois = apoio.pessoa(sessao, nome="Liderança Dois")

    def lider() -> tuple[str, str]:
        return (
            _torres_na_arvore(cliente)[t.nome]["lider"],
            _torres_na_arvore(cliente, torre=t.id)[t.nome]["lider"],
        )

    _abrir_as_telas(cliente)
    _definir_lider(cliente, csrf, t, um)
    assert lider() == ("Liderança Um", "Liderança Um")

    _definir_lider(cliente, csrf, t, dois)
    assert lider() == ("Liderança Dois", "Liderança Dois")

    corpo = {"nome": "Liderança Renomeada", "email": dois.email, "versao": dois.versao}
    _gravar(cliente, csrf, "PUT", f"/api/organizacao/pessoas/{dois.id}", corpo)
    assert lider() == ("Liderança Renomeada", "Liderança Renomeada")

    _definir_lider(cliente, csrf, t, None)
    assert lider() == ("", "")


def test_ca407_ordem_da_torre_e_do_n2_vale_na_arvore_e_no_agrupado(cliente, csrf, area, sessao):
    t1, t2 = (
        _gravar(cliente, csrf, "POST", "/api/organizacao/torres", {"nome": f"Ordem {x}"})
        for x in (apoio.sufixo(), apoio.sufixo())
    )
    # Antes dos N2: a torre com N2 exige o N2 no registro.
    for t in (t1, t2):
        _ativo(cliente, csrf, area, torre_id=t["id"])
    e1, e2 = (
        _gravar(
            cliente,
            csrf,
            "POST",
            "/api/organizacao/n2",
            {"torre_id": t1["id"], "nome": f"N2 {apoio.sufixo()}", "owner": None},
        )
        for _ in range(2)
    )
    nomes = [t1["nome"], t2["nome"]]

    def ordem_na_arvore() -> list[str]:
        return [x for x in _torres_na_arvore(cliente) if x in nomes]

    def ordem_no_agrupado() -> list[str]:
        return [x for x in _grupos_por_torre(cliente) if x in nomes]

    def n2_de_t1() -> list[str]:
        return [x["id"] for x in _torres_na_arvore(cliente)[t1["nome"]]["n2"]]

    assert ordem_na_arvore() == ordem_no_agrupado() == nomes
    assert n2_de_t1() == [e1["id"], e2["id"]]

    _mover(cliente, csrf, "torres", t2["id"], "anterior")

    assert ordem_na_arvore() == ordem_no_agrupado() == nomes[::-1]
    assert n2_de_t1() == [e1["id"], e2["id"]]

    _mover(cliente, csrf, "n2", e1["id"], "seguinte")

    assert ordem_na_arvore() == ordem_no_agrupado() == nomes[::-1]
    assert n2_de_t1() == [e2["id"], e1["id"]]


# -- N2 --------------------------------------------------------------------------------


def test_ca407_ativo_com_n2_de_outra_torre_aparece_na_torre_do_n2(cliente, csrf, area, sessao):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    n = N2(id=f"n2-{apoio.sufixo()}", torre_id=t2.id, nome="N2 Movido", owner="Owner", versao=1)
    sessao.add(n)
    sessao.flush()
    a = _ativo(cliente, csrf, area, torre_id=t1.id)
    sessao.get(Ativo, a["id"]).n2_id = n.id
    sessao.flush()
    assert _ids_na_arvore(cliente) == _ids_em_uso(cliente)
    [torre] = _torres_na_arvore(cliente, torre=t2.id).values()
    assert [x["n2"] for x in torre["n2"] if x["n_ativos"]] == ["N2 Movido"]
    assert _ids_do_no(torre) == {a["id"]}


def test_ca407_n2_movido_leva_os_ativos_para_a_torre_nova(cliente, csrf, area, sessao):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    n = apoio.n2(sessao, t1.id)
    a = _ativo(cliente, csrf, area, torre_id=t1.id, n2_id=n.id)
    _abrir_as_telas(cliente)
    nome = f"N2 Renomeado {apoio.sufixo()}"

    _editar_n2(cliente, csrf, n, torre_id=t2.id, nome=nome, owner="Owner Novo")

    torres = _torres_na_arvore(cliente)
    assert a["id"] not in _ids_do_no(torres[t1.nome])
    [no] = [x for x in torres[t2.nome]["n2"] if x["id"] == n.id]
    esperado = (nome, "Owner Novo")
    assert ([i["id"] for i in no["ativos"]], no["n2"], no["owner"]) == ([a["id"]], *esperado)
    x = _ativo_na_lista(cliente, a, torre=t2.id)
    assert (x["torre_id"], x["n2_nome"], x["owner"]) == (t2.id, *esperado)
    assert a["id"] not in _na_lista(cliente, torre=t1.id)
    assert a["id"] in _grupos_por_torre(cliente)[t2.nome]
    assert _torre_na_ficha(cliente, a) == t1.id


def test_ca407_n2_movido_para_torre_desativada_leva_os_ativos_para_sem_torre(
    cliente, csrf, area, sessao
):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao, ativo=False)
    n = apoio.n2(sessao, t1.id)
    a = _ativo(cliente, csrf, area, torre_id=t1.id, n2_id=n.id)
    _abrir_as_telas(cliente)

    _editar_n2(cliente, csrf, n, torre_id=t2.id)

    torres = _torres_na_arvore(cliente)
    assert t2.nome not in torres
    assert a["id"] not in _ids_do_no(torres[t1.nome])
    assert a["id"] in _ids_do_no(torres["Sem torre"])
    assert _ativo_na_lista(cliente, a)["torre_id"] is None
    assert _torre_na_ficha(cliente, a) == t1.id


def test_ca407_n2_criado_e_apagado_aparece_e_some_da_arvore(cliente, csrf, area, sessao):
    t = apoio.torre(sessao)
    _ativo(cliente, csrf, area, torre_id=t.id)
    _abrir_as_telas(cliente)

    novo = _gravar(
        cliente,
        csrf,
        "POST",
        "/api/organizacao/n2",
        {"torre_id": t.id, "nome": f"N2 Novo {apoio.sufixo()}", "owner": None},
    )
    assert novo["id"] in {x["id"] for x in _torres_na_arvore(cliente)[t.nome]["n2"]}

    _gravar(cliente, csrf, "DELETE", f"/api/organizacao/n2/{novo['id']}")
    assert novo["id"] not in {x["id"] for x in _torres_na_arvore(cliente)[t.nome]["n2"]}


def test_ca407_resumo_separa_n2_de_mesmo_nome_em_torres_desativadas(sessao):
    """Os dois N2 "Infra" vão para "Sem torre" e continuam grupos separados no Início."""
    um = replace(_a(torre=None), n2_id="n2-infra-um", n2_nome="Infra", pendencias=1)
    outro = replace(um, id=UUID(int=2), n2_id="n2-infra-dois")
    grupos = ler_telas.inicio(sessao, [um, outro], Recorte()).fichas_a_completar
    assert sorted((g.grupo, g.torre_id, g.n2_id, tuple(g.sistemas)) for g in grupos) == [
        ("Sem torre · Infra", None, "n2-infra-dois", (outro.id,)),
        ("Sem torre · Infra", None, "n2-infra-um", (um.id,)),
    ]


# -- concorrência ----------------------------------------------------------------------


def test_ca407_desativar_entre_a_fotografia_e_a_tela_nao_some_com_o_ativo(
    cliente, csrf, area, sessao
):
    """A tela sai da estrutura da fotografia: no pior caso, alguns segundos atrasada, inteira."""
    t = apoio.torre(sessao)
    a = _ativo(cliente, csrf, area, torre_id=t.id)
    foto = leituras._fotografia(sessao, CacheDeLeituras(TTL, PISO))

    t.ativo = False
    sessao.flush()

    arvore = ler_telas.tech_for_business(sessao, foto.base, Recorte(), "org").arvore
    [no] = [x for x in arvore.torres if x.id == t.id]
    assert a["id"] in {str(i.id) for x in no.n2 for i in x.ativos} | {
        str(i.id) for i in no.sem_n2
    }
    agrupado = ler_telas.tech_for_business(sessao, foto.base, Recorte(), "torre").agrupado
    [grupo] = [g for g in agrupado.grupos if g.chave == t.nome]
    assert a["id"] in {str(i.id) for i in grupo.ativos}


def test_ca407_impressao_da_estrutura_muda_com_commits_fora_de_ordem():
    """A desativa antes de B renomear, mas confirma depois: o máximo de `atualizado_em` e as
    contagens não mudariam no commit de A."""
    engine = create_engine(URL)
    ids: list[str] = []

    def impressao():
        with Session(engine) as s:
            return base_do_inventario.ler_estrutura(s)

    try:
        with Session(engine) as s:
            primeira, segunda = apoio.torre(s), apoio.torre(s)
            ids = [primeira.id, segunda.id]
            nomes = [primeira.nome, segunda.nome]
            s.commit()
        antes = impressao()
        with Session(engine) as a, Session(engine) as b:
            editar_torre(a, ids[0], TorreEdicao(nome=nomes[0], ativo=False, versao=1))
            a.flush()
            novo = f"Torre {apoio.sufixo()}"
            editar_torre(b, ids[1], TorreEdicao(nome=novo, ativo=True, versao=1))
            b.commit()
            depois_de_b = impressao()
            a.commit()
        depois_de_a = impressao()
        assert antes != depois_de_b
        assert depois_de_b != depois_de_a
    finally:
        with Session(engine) as s:
            s.execute(delete(Torre).where(Torre.id.in_(ids)))
            s.commit()
        engine.dispose()


def _nos_com_o_ativo(base, ativo_id) -> list[str | None]:
    """Lista o nó de torre de cada aparição do ativo na árvore (id, Sem torre, repetição, nó).

    None é o nó "Sem torre".
    """
    arvore = ler_telas._arvore(base.estrutura, list(base), Recorte())
    return [
        t.id
        for t in arvore.torres
        for i in [*t.sem_n2, *(i for x in t.n2 for i in x.ativos)]
        if str(i.id) == ativo_id
    ]


def test_ca407_desativar_durante_a_carga_nao_mistura_estrutura_e_ativos(monkeypatch):
    """Outra conexão confirma no meio da carga: ativos e estrutura do mesmo instante (isolamento).

    A outra conexão cria um N2 na torre, passa o ativo para ele e desativa a torre. Sem o
    REPEATABLE READ, os ativos lidos depois apontariam para um N2 que a estrutura não tem.
    """
    engine = create_engine(URL)
    s = apoio.sufixo()
    torre, antigo, novo = f"torre-{s}", f"torre-{s}-antigo", f"torre-{s}-novo"
    ativo_id = None
    ler_estrutura = base_do_inventario.ler_estrutura

    def outra_conexao_confirma():
        with Session(engine) as outra:
            outra.add(N2(id=novo, torre_id=torre, nome=f"N2 {s} novo", versao=1))
            outra.flush()
            ativo = outra.get(Ativo, ativo_id)
            ativo.n2_id = novo
            outra.get(Torre, torre).ativo = False
            outra.commit()

    def le_e_para(sessao):
        estrutura = ler_estrutura(sessao)
        monkeypatch.setattr(base_do_inventario, "ler_estrutura", ler_estrutura)
        outra_conexao_confirma()
        return estrutura

    try:
        with Session(engine) as inicio:
            inicio.add(Torre(id=torre, nome=f"Torre {s}", ativo=True, versao=1))
            inicio.flush()
            inicio.add(N2(id=antigo, torre_id=torre, nome=f"N2 {s}", versao=1))
            inicio.flush()
            ativo = Ativo(
                codigo=f"T-{s}",
                nome=f"Sistema {s}",
                nome_normalizado=f"sistema {s}",
                descricao="Faz o trabalho de teste",
                situacao="em-uso",
                torre_id=torre,
                n2_id=antigo,
            )
            inicio.add(ativo)
            inicio.commit()
            ativo_id = ativo.id
        monkeypatch.setattr(base_do_inventario, "ler_estrutura", le_e_para)

        with Session(engine) as leitura:
            base = base_do_inventario.carregar_consistente(leitura)

        [a] = [x for x in base if x.id == ativo_id]
        assert (a.n2_id, a.torre_id) == (antigo, torre)
        assert a.n2_id in {n.id for n in base.estrutura.n2s}
        assert _nos_com_o_ativo(base, str(ativo_id)) == [torre]

        with Session(engine) as leitura:
            depois = base_do_inventario.carregar_consistente(leitura)
        [a] = [x for x in depois if x.id == ativo_id]
        assert (a.n2_id, a.torre_id) == (novo, None)
        assert _nos_com_o_ativo(depois, str(ativo_id)) == [None]
    finally:
        with Session(engine) as fim:
            fim.execute(delete(Ativo).where(Ativo.codigo == f"T-{s}"))
            fim.execute(delete(N2).where(N2.torre_id == torre))
            fim.execute(delete(Torre).where(Torre.id == torre))
            fim.commit()
        engine.dispose()


# -- torre dos BPs ---------------------------------------------------------------------


def test_ca407_marca_dos_bps_trocada_aparece_nas_duas_torres(cliente, csrf, area, sessao):
    t1, t2 = apoio.torre(sessao), apoio.torre(sessao)
    for t in (t1, t2):
        _ativo(cliente, csrf, area, torre_id=t.id)
    _abrir_as_telas(cliente)

    _editar_torre(cliente, csrf, t1, business_partners=True)
    torres = _torres_na_arvore(cliente)
    assert (torres[t1.nome]["bp"], torres[t2.nome]["bp"]) == (True, False)

    _editar_torre(cliente, csrf, t2, business_partners=True)
    torres = _torres_na_arvore(cliente)
    assert (torres[t1.nome]["bp"], torres[t2.nome]["bp"]) == (False, True)


def test_ca415_torre_dos_bps_desativada_some_das_telas_e_os_ativos_vao_para_sem_torre(
    cliente, csrf, area, sessao
):
    """A torre dos BPs desativada sai de toda tela, como as outras; reativada, volta.

    O ativo de outra torre com BP de negócio marcado fica na torre dele, e a ficha mantém o BP.
    """
    t, outra = apoio.torre(sessao), apoio.torre(sessao)
    # Antes do BP: a torre com N2 exige o N2 no registro.
    pai, modulo = _plataforma_na_torre(cliente, csrf, area, sessao, t.id)
    b = _ativo(cliente, csrf, area, torre_id=outra.id)
    bp = apoio.n2(sessao, t.id)
    _editar_torre(cliente, csrf, t, business_partners=True)
    # Pela API, como na ficha: escolher o BP limpa o "não se aplica".
    versao = cliente.get(f"/api/ativos/{b['id']}").json()["versao"]
    corpo = {"versao": versao, "bp_n2_id": bp.id}
    _gravar(cliente, csrf, "PATCH", f"/api/ativos/{b['id']}/paisagem", corpo)

    def bp_de_b() -> tuple[str | None, bool]:
        paisagem = cliente.get(f"/api/ativos/{b['id']}").json()["paisagem"]
        return paisagem["bp_n2_id"], paisagem["bp_nao_se_aplica"]

    def torres_da_lista() -> set[str | None]:
        return {_ativo_na_lista(cliente, x)["torre_nome"] for x in (pai, modulo)}

    assert bp_de_b() == (bp.id, False)

    def aparece_na_torre_dos_bps() -> None:
        torres = _torres_na_arvore(cliente)
        assert (torres[t.nome]["bp"], _ids_do_no(torres[t.nome])) == (
            True,
            {pai["id"], modulo["id"]},
        )
        assert _nos_da_arvore_com(cliente, b["id"]) == [outra.nome]
        assert pai["id"] in _grupos_por_torre(cliente)[t.nome]
        assert torres_da_lista() == {t.nome}
        assert modulo["id"] in _modulos_na_plataforma(cliente, t.id, pai)
        assert _torre_na_busca(cliente, pai) == {t.nome}
        telas = _telas_no_recorte(cliente, t.id, pai["nome"])
        assert [url for url, texto in telas.items() if pai["id"] not in texto] == []

    aparece_na_torre_dos_bps()

    _editar_torre(cliente, csrf, t, ativo=False)

    torres = _torres_na_arvore(cliente)
    assert t.nome not in torres
    assert {pai["id"], modulo["id"]} <= _ids_do_no(torres["Sem torre"])
    assert _nos_da_arvore_com(cliente, b["id"]) == [outra.nome]
    assert _ids_na_arvore(cliente) == _ids_em_uso(cliente)
    grupos = _grupos_por_torre(cliente)
    assert t.nome not in grupos
    assert pai["id"] in grupos[""]
    assert b["id"] in grupos[outra.nome]
    assert b["id"] not in grupos[""]
    assert torres_da_lista() == {None}
    assert _torre_na_busca(cliente, pai) == {""}
    assert _telas_que_mostram(cliente, t.id, pai["nome"], pai["id"], modulo["id"]) == []
    assert _torres_na_arvore(cliente, torre=t.id) == {}
    # O cadastro não muda: a ficha mostra a torre e o BP gravados.
    assert _torre_na_ficha(cliente, pai) == t.id
    assert bp_de_b() == (bp.id, False)

    _editar_torre(cliente, csrf, t, ativo=True)

    aparece_na_torre_dos_bps()


def test_ca415_torre_dos_bps_ativa_sem_bp_nem_ativo_some_da_arvore(cliente, csrf, sessao):
    """A regra própria do grupo dos BPs: ativo, mas sem nenhum BP e sem ativo, ele some."""
    t = apoio.torre(sessao)
    _editar_torre(cliente, csrf, t, business_partners=True)

    assert t.nome not in _torres_na_arvore(cliente)

    apoio.n2(sessao, t.id)

    assert _torres_na_arvore(cliente)[t.nome]["bp"] is True


def test_ca407_torre_dos_bps_desativada_so_com_bps_sai_da_arvore(cliente, csrf, sessao):
    """A regra de antes do CA-407: a torre dos BPs desativada e sem ativo não aparece."""
    t = apoio.torre(sessao)
    apoio.n2(sessao, t.id)
    _editar_torre(cliente, csrf, t, business_partners=True)
    assert t.nome in _torres_na_arvore(cliente)

    _editar_torre(cliente, csrf, t, ativo=False)

    assert t.nome not in _torres_na_arvore(cliente)


def test_ca407_a_torre_dos_bps_da_fotografia_e_a_marca_de_agora(sessao):
    """A torre dos BPs da fotografia é a marca de agora (BP, marca, itens, business partners)."""
    sem_marca = base_do_inventario.ler_estrutura(sessao).torre_dos_bps()
    assert sem_marca == ler_torre_dos_bps(sessao)
    t = apoio.torre_dos_bps(sessao)
    n1, n2 = apoio.n2(sessao, t.id), apoio.n2(sessao, t.id)
    apoio.n2(sessao, apoio.torre(sessao).id)
    marca = base_do_inventario.ler_estrutura(sessao).torre_dos_bps()
    assert marca == ler_torre_dos_bps(sessao)
    assert (marca.torre_id, marca.itens) == (t.id, frozenset({n1.id, n2.id}))


@pytest.mark.parametrize(
    ("ativa", "dos_bps", "aparece"),
    [(True, False, True), (False, False, False), (False, True, False), (True, True, True)],
)
def test_ca415_toda_torre_desativada_sai_das_telas_a_dos_bps_inclusive(ativa, dos_bps, aparece):
    torre = TorreNaBase(id="t", nome="Torre", ativa=ativa, ordem=0, dos_bps=dos_bps)
    assert torre_aparece_nas_telas(torre) is aparece
